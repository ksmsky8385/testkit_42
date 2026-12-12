#!/usr/bin/env python3
import argparse
import json
import os
import pwd
import shutil
import signal
import subprocess
import tarfile
from contextlib import ExitStack, contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue
import re
from tempfile import TemporaryDirectory
from threading import Event, Thread, main_thread
from time import monotonic, sleep
from urllib.request import urlopen
from urllib.error import HTTPError
from urllib.parse import urlsplit
from uuid import uuid4


TRAINING_USERNAME = None  # None or an empty string uses the OS login name.
BROWSER_TIMEOUT = 15
BACKGROUND_BROWSER_TIMEOUT = 75


BRIDGE = r"""<script>
(async () => {
  const level = Number(location.pathname.match(/level(\d+)\.html$/)?.[1] ?? 0);
  const defaultUsername = __REPLAY_USERNAME__;
  const login = document.getElementById('input_login');
  if (login) login.value = defaultUsername;
  async function poll() {
    try {
      const query = document.hidden ? '?background=1' : '';
      const r = await fetch('/__replay/command' + query, {cache: 'no-store'});
      if (!r.ok) return;
      const c = await r.json();
      if (!c) return;
      if (c.start) {
        if (level === 1 && localStorage.getItem('g_my_login')) {
          await report(c.id, '');
        } else if (login) {
          const start = document.querySelector('#tab_0 input[value="Start!"]');
          if (!login.value.trim() || !start) {
            await report(c.id, 'Please enter a Training username and start the test again.');
          } else {
            start.click();
          }
        } else {
          location.replace('/');
        }
        return;
      }
      if (c.page) {
        const currentLogin = localStorage.getItem('g_my_login');
        const trainingLogin = c.training
          ? login?.value.trim() || currentLogin ||
            localStorage.getItem('g_saved_login') || defaultUsername
          : currentLogin;
        if (trainingLogin !== currentLogin) {
          localStorage.setItem('g_my_login', trainingLogin);
          location.replace(c.page);
        } else if (location.pathname !== c.page) {
          location.replace(c.page);
        } else {
          await report(c.id, '');
        }
        return;
      }
      if (c.advance && level === c.level + 1) {
        await report(c.id, '');
        return;
      }
      if (c.level !== level) return;
      let message = '';
      try {
        if (!localStorage.getItem('g_my_login')) {
          throw Error('Please sign in to Training in your browser.');
        } else if (c.exportName) {
          const button = document.querySelector('#goals_id input[value="Get my config"]');
          if (!button) throw Error('The "Get my config" button is unavailable.');
          const download = window.my_download;
          let started = false;
          window.my_download = (_, text) => {
            download(c.exportName, text);
            started = true;
          };
          try {
            button.click();
          } finally {
            window.my_download = download;
          }
          if (!started) throw Error('Could not start the config download.');
        } else if (c.fields) {
          const entries = Object.entries(c.fields).map(([id, value]) => {
            const field = document.getElementById(id);
            if (!(field instanceof HTMLInputElement) || field.disabled ||
                field.readOnly) throw Error('Field is missing or cannot be edited: ' + id);
            return [field, value];
          });
          const check = c.check
            ? document.querySelector('#goals_id input[value="Check again"]')
            : null;
          if (c.check && !check) throw Error('The "Check again" button is unavailable.');
          for (const [field, value] of entries) field.value = value;
          if (check) check.click();
        } else {
          const label = level === 10 ? 'Complete!' : 'Next level';
          const button = document.querySelector(`#goals_id input[value="${label}"]`);
          if (!button) throw Error('Please fix any failed goals and click "Check again" before continuing.');
          if (c.advance) {
            button.click();
            return;
          }
        }
      } catch (e) { message = String(e.message); }
      await report(c.id, message);
    } catch (_) {
      // The terminal may have stopped the server.
    } finally { setTimeout(poll, 400); }
  }
  async function report(id, message) {
    await fetch('/__replay/result', {
      method: 'POST', keepalive: true, body: JSON.stringify({id, message})
    });
  }
  addEventListener('load', poll, {once: true});
  addEventListener('pagehide', () => {
    fetch('/__replay/command?leaving=1', {keepalive: true}).catch(() => {});
  });
})();
</script>""".encode("utf-8")


def fields(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"ifs", "routes"}:
        raise ValueError('Please provide an exported JSON file containing "ifs" and "routes".')
    result = {}
    for group, keys in (("ifs", {"ip", "mask"}), ("routes", {"route", "gate"})):
        if not isinstance(data[group], dict):
            raise ValueError(f'"{group}" must be a JSON object.')
        for name, entry in data[group].items():
            if not isinstance(entry, dict) or entry.keys() - keys:
                raise ValueError(f"Invalid entry: {group}.{name}")
            # NetPractice exports read-only entries as empty objects.
            if entry and not re.fullmatch(r"[A-Za-z0-9_]+", name):
                raise ValueError(f"Invalid entry: {group}.{name}")
            for key, value in entry.items():
                if not isinstance(value, str):
                    raise ValueError(f"Expected a string for {name}.{key}.")
                result[f"{key}_{name}"] = value
    return result


def choose(*options):
    choices = {str(number): number for number in range(1, len(options) + 1)}
    for number, option in enumerate(options, start=1):
        print(f"{number}. {option}")
    keys = "/".join(choices)
    while True:
        choice = input(f"Please choose ({keys}): ").strip()
        if choice in choices:
            return choices[choice]


def move_downloaded_json(path, level):
    source = Path.home() / "Downloads" / path.name
    try:
        if not source.is_file():
            print(f"Level {level}: {path.name} was not found in ~/Downloads.")
            return
        answer = input(
            f"Level {level}: Found {path.name} in ~/Downloads. "
            "Move it to the project root? (Enter/y to move): "
        ).strip().lower()
        if answer not in ("", "y"):
            return
        fields(source)
        subprocess.run(["mv", "-nT", "--", source, path], check=True)
        if source.is_file():
            print(f"{path.name} already exists in the project root. Using that file.")
        else:
            print(f"Moved {path.name} to the project root.")
    except (OSError, ValueError, subprocess.CalledProcessError) as err:
        print(f"Could not import {path.name}: {err}")


def wait_for_fields(path, level):
    while True:
        try:
            return fields(path)
        except FileNotFoundError:
            print(f"Missing file: {path.name}")
            print("Please add it to the project root before retrying.")
            choice = choose(
                "Retry this file", "Check the Downloads folder", "Return to the start screen"
            )
            if choice == 3:
                return None
            if choice == 2:
                move_downloaded_json(path, level)


class BrowserClosed(Exception):
    pass


@contextmanager
def open_browser(url, notify_closed):
    browser = (shutil.which("google-chrome") or shutil.which("chromium")
               or shutil.which("chromium-browser"))
    if not browser:
        print("Please open the URL above. Chrome or Chromium is needed for auto-close.")
        yield
        return

    with TemporaryDirectory(prefix="netpractice-browser-") as profile:
        try:
            process = subprocess.Popen(
                [browser, f"--user-data-dir={profile}", "--no-first-run",
                 "--no-default-browser-check", "--disable-background-mode", f"--app={url}"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            print("Could not open the browser. Please open the URL above.")
            yield
            return

        closing = Event()

        def watch_browser():
            process.wait()
            if not closing.is_set():
                notify_closed()

        watcher = Thread(target=watch_browser, daemon=True)
        try:
            watcher.start()
            yield
        finally:
            closing.set()
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=5)
            except ProcessLookupError:
                process.wait()
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            finally:
                if watcher.ident is not None:
                    watcher.join()


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, body, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        request = urlsplit(self.path)
        path = request.path
        if path == "/__replay/command":
            timeout = BACKGROUND_BROWSER_TIMEOUT if request.query == "background=1" else BROWSER_TIMEOUT
            self.server.browser_deadline = monotonic() + timeout
            if request.query != "leaving=1":
                self.server.browser_connected.set()
            self.reply(json.dumps(self.server.command).encode(), "application/json")
        else:
            try:
                with urlopen(self.server.upstream + self.path, timeout=5) as response:
                    body = response.read()
                    mime = response.headers.get("Content-Type", "application/octet-stream")
                if path in ("/", "/index.html", "/end.html") or re.fullmatch(
                    r"/level(?:[1-9]|10)\.html", path
                ):
                    body = body.replace(b"</body>", self.server.bridge + b"</body>", 1)
                self.reply(body, mime)
            except HTTPError as err:
                self.send_error(err.code)
            except OSError:
                self.send_error(502, "NetPractice server unavailable")

    def do_POST(self):
        size = self.headers.get("Content-Length", "0")
        if (self.path != "/__replay/result" or not size.isdecimal()
                or not 0 < int(size) <= 4096):
            self.send_error(400)
            return
        try:
            result = json.loads(self.rfile.read(int(size)))
            if not isinstance(result["id"], int) or not isinstance(
                    result["message"], str):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            self.send_error(400)
            return
        current = self.server.command
        if current and current["id"] == result["id"]:
            self.server.command = None
            self.server.results.put(result)
        self.reply(b"{}", "application/json")


def extract_app(archive: Path, app_locations: tuple[Path, ...]) -> Path:
    if not hasattr(tarfile, "data_filter"):
        raise ValueError("Automatic extraction requires Python 3.12 or newer.")
    # Stage extraction so a failed or incomplete archive leaves no tool directory.
    with TemporaryDirectory(prefix=".netpractice-", dir=archive.parent) as staging:
        stage = Path(staging)
        with tarfile.open(archive, "r:gz") as bundle:
            bundle.extractall(stage, filter="data")

        for app in app_locations:
            candidate = stage / app.relative_to(archive.parent)
            if (
                not candidate.is_symlink()
                and not candidate.parent.is_symlink()
                and (candidate / "level1.html").is_file()
                and (candidate / "run.sh").is_file()
            ):
                break
        else:
            raise ValueError(f"{archive.name} does not contain the NetPractice tool.")

        for app in app_locations:
            if app.exists() or app.is_symlink() or app.parent.is_symlink():
                continue
            app.parent.mkdir(exist_ok=True)
            subprocess.run(["mv", "-nT", "--", candidate, app], check=True)
            if not candidate.exists():
                return app
        raise FileExistsError("No free NetPractice tool directory for extraction.")


def main():
    parser = argparse.ArgumentParser(description="Replay exported JSON in NetPractice Training.")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    project = Path(__file__).resolve().parent
    app_locations = (
        project / "net_practice",
        project / "net_practice.1.9" / "net_practice",
    )
    for app in app_locations:
        if (app / "level1.html").is_file() and (app / "run.sh").is_file():
            break
    else:
        archive = project / "net_practice.1.9.tgz"
        if not archive.is_file():
            locations = ", ".join(str(path) for path in app_locations)
            parser.error(f"Could not find the tool in {locations} or the archive {archive}.")
        try:
            app = extract_app(archive, app_locations)
        except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as error:
            parser.error(f"Could not extract {archive.name}: {error}")
    with ThreadingHTTPServer(("127.0.0.1", args.port),
                             partial(Handler, directory=str(app))) as server:
        # Let run.sh choose the port; open only the replay frontend.
        launch = r"""
xdg-open() { :; }
python3() {
    printf 'REPLAY_PORT=%s\n' "$3"
    exec python3 "$@" --bind 127.0.0.1
}
source "$1"
"""
        backend = subprocess.Popen(
            ["bash", "-c", launch, "netpractice", str(app / "run.sh")],
            cwd=app, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, start_new_session=True,
        )
        try:
            run_replay(server, backend, project, parser)
        finally:
            try:
                os.killpg(backend.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            backend.wait()
            backend.stdout.close()


def fill_level(level, values, send, *, check=False):
    error = send(level, fields=values, check=check)
    if error:
        raise ValueError(error)
    count = len(values)
    noun = "field" if count == 1 else "fields"
    print(f"Level {level}: Filled {count} {noun}.")
    for field_id, value in values.items():
        print(f"  {field_id} = {json.dumps(value)}")
    if check:
        print('Clicked "Check again".')
    else:
        print('Please click the "Check again" button.')


def run_training(project, send):
    error = send(start=True)
    if error:
        raise ValueError(error)

    for level in range(1, 11):
        values = wait_for_fields(project / f"level{level}.json", level)
        if values is None:
            return False
        fill_level(level, values, send, check=True)
        action = "Confirm Level 10" if level == 10 else "Next level"
        while True:
            answer = input(f"{action}? (Enter/y continue, n/q menu): ").strip().lower()
            if answer in ("n", "q"):
                return False
            if answer not in ("", "y"):
                continue
            error = send(level, advance=level < 10)
            if not error:
                break
            print(error)
    return True


def export_level(level, path, send):
    source = Path.home() / "Downloads" / f"{path.stem}-{uuid4().hex}.json"
    error = send(level, exportName=source.name)
    if error:
        raise ValueError(error)

    deadline = monotonic() + BROWSER_TIMEOUT
    while not source.is_file():
        if monotonic() >= deadline:
            raise ValueError(f"Download did not finish in ~/Downloads: {source.name}")
        sleep(0.2)
    fields(source)

    overwrite = path.exists() or path.is_symlink()
    if overwrite:
        print(f"{path.name} already exists in the project root.")
        if choose("Overwrite existing file", "Cancel") == 2:
            print(f"Export kept in ~/Downloads/{source.name}.")
            return

    flags = "-fT" if overwrite else "-nT"
    subprocess.run(["mv", flags, "--", source, path], check=True)
    if source.exists():
        print(f"{path.name} already exists. Export kept in ~/Downloads/{source.name}.")
    else:
        print(f"Level {level}: Exported to {path}.")


def browse_levels(project, navigate, send):
    while True:
        level = input("Please enter a level (1-10, Enter for menu): ").strip()
        if not level:
            return
        if not re.fullmatch(r"[1-9]|10", level):
            continue
        level = int(level)
        navigate(f"/level{level}.html", training=True)
        path = project / f"level{level}.json"
        while True:
            choice = choose(
                "Import JSON file", "Export JSON file", "View another level",
                "Return to the start screen",
            )
            if choice == 4:
                return
            if choice == 3:
                break
            try:
                if choice == 2:
                    export_level(level, path, send)
                else:
                    fill_level(level, fields(path), send)
            except FileNotFoundError:
                print(f"Missing file: {path.name}")
            except (OSError, ValueError, subprocess.CalledProcessError) as err:
                print(f"Error: {err}")


def run_replay(server, backend, project, parser):
    port = None
    for line in backend.stdout:
        match = re.fullmatch(r"REPLAY_PORT=(\d+)\n", line)
        if match:
            port = int(match[1])
            break
    if port is None:
        parser.exit(1, "Could not get the server port from run.sh.\n")
    server.upstream = f"http://127.0.0.1:{port}"
    for _ in range(30):
        try:
            with urlopen(server.upstream + "/", timeout=0.5):
                break
        except OSError:
            if backend.poll() is not None:
                parser.exit(1, "The NetPractice server exited during startup.\n")
            sleep(0.1)
    else:
        parser.exit(1, "Could not connect to the NetPractice server.\n")
    server.command = None
    server.results = Queue()
    server.browser_connected = Event()
    server.browser_deadline = 0
    username = (TRAINING_USERNAME or "").strip() or pwd.getpwuid(os.getuid()).pw_name
    username_json = json.dumps(username).replace("<", "\\u003c")
    server.bridge = BRIDGE.replace(b"__REPLAY_USERNAME__", username_json.encode(), 1)
    Thread(target=server.serve_forever, daemon=True).start()
    serial = 0

    def send(level=None, **payload):
        nonlocal serial
        serial += 1
        server.command = dict(level=level, id=serial, **payload)
        try:
            result = server.results.get(timeout=12)
        except Empty:
            server.command = None
            target = f"Level {level}" if level is not None else "NetPractice"
            raise ValueError(f"No response from the browser. Please check that {target} is open.")
        return result["message"]

    def navigate(page, *, training=False):
        send(page=page, training=training)

    browser = ExitStack()
    closing = Event()
    stopping = False

    def browser_closed(_signum, _frame):
        nonlocal stopping
        if not stopping:
            stopping = True
            raise BrowserClosed

    def notify_closed():
        # Interrupt input() even when the terminal is waiting for a choice.
        signal.pthread_kill(main_thread().ident, signal.SIGUSR1)

    def watch_connection():
        while not closing.wait(1):
            if monotonic() >= server.browser_deadline:
                notify_closed()
                return

    previous_handler = signal.signal(signal.SIGUSR1, browser_closed)
    connection_watcher = Thread(target=watch_connection, daemon=True)
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True)
        if choose("Open a dedicated browser window", "Open manually") == 1:
            browser.enter_context(open_browser(url, notify_closed))
        else:
            print("Please open the URL above in your preferred browser.")
        print(f"Default Training username: {username}")
        print("Waiting for the browser to connect...", flush=True)
        server.browser_connected.wait()
        connection_watcher.start()
        print("Browser connected.")
        while True:
            choice = choose("Start test", "Browse levels", "Quit")
            if choice == 3:
                return
            try:
                if choice == 1:
                    while run_training(project, send):
                        print("All 10 levels completed.")
                        if choose("Restart from Level 1", "Return to the start screen") == 2:
                            break
                        navigate("/")
                else:
                    browse_levels(project, navigate, send)
                navigate("/")
            except ValueError as err:
                print(f"Error: {err}")
                print(f"Please open {url} to return to the start screen.")
    except BrowserClosed:
        print("\nBrowser disconnected. Exiting.")
    except (EOFError, KeyboardInterrupt):
        print("\nExiting.")
    except (OSError, ValueError) as err:
        parser.exit(1, f"Error: {err}\n")
    finally:
        stopping = True
        closing.set()
        try:
            browser.close()
        finally:
            if connection_watcher.ident is not None:
                connection_watcher.join()
            signal.signal(signal.SIGUSR1, previous_handler)
            server.shutdown()


if __name__ == "__main__":
    main()
