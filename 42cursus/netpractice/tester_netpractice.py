#!/usr/bin/env python3
import argparse
import json
import os
import pwd
import shutil
import signal
import subprocess
import sys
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
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4


TRAINING_USERNAME = None  # None or an empty string uses the OS login name.
BROWSER_TIMEOUT = 15
BACKGROUND_BROWSER_TIMEOUT = 75
EVALUATION_SECONDS = 15 * 60


BRIDGE = r"""<script>
(async () => {
  const level = Number(location.pathname.match(/level(\d+)\.html$/)?.[1] ?? 0);
  const defaultUsername = __REPLAY_USERNAME__;
  const login = document.getElementById('input_login');
  if (login) login.value = defaultUsername;
  let timer, deadline, timeOverDialog, pauseButton, pausedRemaining;
  let timeOverShown = false;
  function renderTimer() {
    if (deadline === undefined) return;
    const remaining = Math.max(0, Math.ceil(
      (pausedRemaining ?? (deadline - performance.now())) / 1000));
    const minutes = String(Math.floor(remaining / 60)).padStart(2, '0');
    const seconds = String(remaining % 60).padStart(2, '0');
    const label = pausedRemaining === undefined ? 'Time remaining' : 'Paused';
    timer.value = remaining ? `${label}: ${minutes}:${seconds}` : 'Time over';
    if (!remaining && !timeOverShown) {
      timeOverShown = true;
      pauseButton.disabled = true;
      timer.style.color = '#b91c1c';
      timer.style.fontWeight = 'bold';
      timeOverDialog.showModal();
    }
  }
  async function poll() {
    try {
      const query = new URLSearchParams();
      if (document.hidden) query.set('background', '1');
      if (!localStorage.getItem('g_my_login')) {
        const levels = JSON.parse(localStorage.getItem('g_my_eval') ?? '[]');
        if (location.pathname === '/end.html' && levels.length === 3) {
          query.set('evaluationEnded', '1');
        } else if (level >= 6 && levels.at(-1) === level) {
          query.set('evaluationRound', String(levels.length));
          query.set('evaluationLevel', String(level));
        }
      }
      const r = await fetch('/__replay/command?' + query, {cache: 'no-store'});
      if (!r.ok) return;
      const remaining = r.headers.get('X-Evaluation-Remaining-Ms');
      if (timer) {
        timer.hidden = remaining === null;
        pauseButton.hidden = timer.hidden;
        if (timer.hidden) {
          deadline = undefined;
          pausedRemaining = undefined;
        } else {
          const paused = r.headers.get('X-Evaluation-Paused') === '1';
          const estimate = performance.now() + Number(remaining);
          deadline = paused || pausedRemaining !== undefined
            ? estimate : Math.min(deadline ?? estimate, estimate);
          pausedRemaining = paused ? Number(remaining) : undefined;
          pauseButton.textContent = paused ? 'Resume' : 'Pause';
          renderTimer();
        }
      }
      const c = await r.json();
      if (!c) return;
      if (c.refreshHome) {
        await report(c.id, '');
        if (location.pathname === '/') location.reload();
        else location.replace('/');
        return;
      }
      if (c.evaluation) {
        if (level >= 6 && !localStorage.getItem('g_my_login')) {
          await report(c.id, '');
        } else if (login) {
          const start = document.querySelector('#tab_1 input[value="Start!"]');
          if (start) start.click();
          else await report(c.id, 'The Evaluation start button is unavailable.');
        } else {
          location.replace('/');
        }
        return;
      }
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
      let config;
      try {
        if (!localStorage.getItem('g_my_login')) {
          throw Error('Please sign in to Training in your browser.');
        } else if (c.exportConfig) {
          const button = document.querySelector('#goals_id input[value="Get my config"]');
          if (!button) throw Error('The "Get my config" button is unavailable.');
          const download = window.my_download;
          window.my_download = (_, text) => {
            config = text;
          };
          try {
            button.click();
          } finally {
            window.my_download = download;
          }
          if (typeof config !== 'string') throw Error('Could not export the configuration.');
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
      await report(c.id, message, config);
    } catch (_) {
      // The terminal may have stopped the server.
    } finally { setTimeout(poll, 400); }
  }
  async function report(id, message, config) {
    await fetch('/__replay/result', {
      method: 'POST', keepalive: config === undefined,
      body: JSON.stringify({id, message, config})
    });
  }
  addEventListener('load', () => {
    const goals = document.getElementById('goals_id');
    if (level && goals) {
      const fields = document.querySelectorAll('input[type="text"], textarea');
      for (const field of fields) field.autocomplete = 'off';
      const controls = document.createElement('div');
      controls.setAttribute('role', 'group');
      controls.setAttribute('aria-label', 'NetPractice tester controls');
      Object.assign(controls.style, {
        position: 'fixed', left: '0.5rem', bottom: '0.5rem', zIndex: '10',
        display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem',
        maxWidth: 'calc(100vw - 2rem)', boxSizing: 'border-box',
        padding: '0.5rem', background: '#fff', color: '#172033',
        border: '1px solid #aab4c2', borderRadius: '0.5rem',
        boxShadow: '0 2px 6px #0003'
      });
      document.body.append(controls);
      const clear = document.createElement('button');
      clear.type = 'button';
      clear.textContent = 'Clear editable fields';
      clear.addEventListener('click', () => {
        for (const field of fields) {
          if (!field.matches(':disabled') && !field.readOnly) field.value = '';
        }
        goals.querySelector('input[value="Check again"]')?.click();
      });
      controls.append(clear);
      if (level >= 6 && !localStorage.getItem('g_my_login')) {
        pauseButton = document.createElement('button');
        pauseButton.type = 'button';
        pauseButton.hidden = true;
        pauseButton.textContent = 'Pause';
        pauseButton.addEventListener('click', async () => {
          pauseButton.disabled = true;
          try {
            await fetch('/__replay/evaluation-pause', {
              method: 'POST', body: pausedRemaining === undefined ? '1' : '0'
            });
          } finally {
            pauseButton.disabled = timeOverShown;
          }
        });
        timer = document.createElement('output');
        timer.hidden = true;
        controls.append(pauseButton, timer);
        timeOverDialog = document.createElement('dialog');
        timeOverDialog.setAttribute('aria-labelledby', 'evaluation-time-over');
        timeOverDialog.innerHTML = `
          <form method="dialog">
            <h2 id="evaluation-time-over" style="color: #b91c1c">Time over</h2>
            <p>The evaluation time has expired.</p>
            <p>Return to the start screen or stay on this level?</p>
            <button value="stay" autofocus>Stay on this level</button>
            <button value="start">Go to start screen</button>
          </form>`;
        timeOverDialog.addEventListener('close', () => {
          if (timeOverDialog.returnValue === 'start') location.replace('/');
        });
        document.body.append(timeOverDialog);
        setInterval(renderTimer, 250);
        goals.addEventListener('click', event => {
          if (event.target.matches('input[value="Next"]') &&
              deadline !== undefined &&
              (pausedRemaining !== undefined || performance.now() >= deadline)) {
            event.preventDefault();
            event.stopImmediatePropagation();
            renderTimer();
          }
        }, true);
      }
    }
    poll();
  }, {once: true});
  addEventListener('pagehide', () => {
    fetch('/__replay/command?leaving=1', {keepalive: true}).catch(() => {});
  });
})();
</script>""".encode("utf-8")


def fields(path):
    return parse_fields(path.read_text(encoding="utf-8"))


def parse_fields(config: str) -> dict[str, str]:
    data = json.loads(config)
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


def show_screen(section: str) -> None:
    styled = sys.stdout.isatty() and os.environ.get("TERM", "dumb") != "dumb"
    if styled:
        print("\033[H\033[2J\033[3J", end="")
    banner = "╭──────────────────────────╮\n│  NetPractice Tester 1.0  │\n╰──────────────────────────╯"
    if styled:
        banner = f"\033[1;36m{banner}\033[0m"
    title = f"\033[1m{section}\033[0m" if styled else section
    print(f"{banner}\n\n{title}\n", flush=True)


def prompt(instructions: str) -> str:
    print(f"\n{instructions}")
    return input("  > ").strip()


def choose(*options):
    choices = {str(number): number for number in range(1, len(options) + 1)}
    for number, option in enumerate(options, start=1):
        print(f"  [{number}]  {option}")
    instructions = f"Choose an option (1–{len(options)})."
    while True:
        choice = prompt(instructions)
        if choice in choices:
            return choices[choice]
        instructions = f"Invalid selection. Enter a number from 1 to {len(options)}."


def move_downloaded_json(path, level):
    source = Path.home() / "Downloads" / path.name
    try:
        if not source.is_file():
            print(f"Level {level}: {path.name} was not found in ~/Downloads.")
            return
        print(f"Found: ~/Downloads/{path.name}")
        answer = prompt("Move to the project root? Enter / y to move, any other key to cancel.").lower()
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
            print("Add it to the project root before retrying.\n")
            choice = choose(
                "Retry this file", "Check the Downloads folder", "Return to the start screen"
            )
            if choice == 3:
                return None
            if choice == 2:
                show_screen(f"Level {level} · Check Downloads")
                move_downloaded_json(path, level)
            else:
                show_screen(f"Level {level} · Retry JSON import")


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
                 "--no-default-browser-check", "--disable-background-mode",
                 "--disable-features=OutdatedBuildDetector", f"--app={url}"],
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


def evaluation_now(now: float, pause: tuple[float | None, float]) -> float:
    paused_at, paused_seconds = pause
    return (now if paused_at is None else paused_at) - paused_seconds


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, body, mime, *, remaining_ms: int | None = None, paused: bool = False):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if remaining_ms is not None:
            self.send_header("X-Evaluation-Remaining-Ms", str(remaining_ms))
            self.send_header("X-Evaluation-Paused", "1" if paused else "0")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        request = urlsplit(self.path)
        path = request.path
        if path == "/__replay/command":
            query = parse_qs(request.query)
            now = monotonic()
            timeout = BACKGROUND_BROWSER_TIMEOUT if "background" in query else BROWSER_TIMEOUT
            self.server.browser_deadline = now + timeout
            if "leaving" not in query:
                self.server.browser_connected.set()
            deadline = self.server.evaluation_deadline
            pause = self.server.evaluation_pause
            remaining_ms = None
            if deadline is not None:
                now = evaluation_now(now, pause)
                remaining_ms = max(0, int((deadline - now) * 1000))
                if (
                    pause[0] is None
                    and now < deadline
                    and self.server.evaluation_finished_at is None
                ):
                    rounds = self.server.evaluation_rounds
                    level = query.get("evaluationLevel", [""])[0]
                    round_number = query.get("evaluationRound", [""])[0]
                    if (
                        len(rounds) < 3
                        and round_number == str(len(rounds) + 1)
                        and re.fullmatch(r"[6-9]|10", level)
                        and all(previous != int(level) for previous, _ in rounds)
                    ):
                        rounds.append((int(level), now))
                        self.server.evaluation_level = int(level)
                    if "evaluationEnded" in query and len(rounds) == 3:
                        self.server.evaluation_finished_at = now
                        self.server.evaluation_ended.set()
            self.reply(json.dumps(self.server.command).encode(), "application/json",
                       remaining_ms=remaining_ms, paused=pause[0] is not None)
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
        if self.path == "/__replay/evaluation-pause":
            self.set_evaluation_pause()
            return
        size = self.headers.get("Content-Length", "0")
        if (self.path != "/__replay/result" or not size.isdecimal()
                or not 0 < int(size) <= 64 * 1024):
            self.send_error(400)
            return
        try:
            result = json.loads(self.rfile.read(int(size)))
            if not isinstance(result["id"], int) or not isinstance(
                    result["message"], str):
                raise ValueError
            if "config" in result and not isinstance(result["config"], str):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            self.send_error(400)
            return
        current = self.server.command
        if current and current["id"] == result["id"]:
            if current.get("evaluation") and not result["message"]:
                self.server.evaluation_deadline = monotonic() + EVALUATION_SECONDS
            self.server.command = None
            self.server.results.put(result)
        self.reply(b"{}", "application/json")

    def set_evaluation_pause(self) -> None:
        if self.headers.get("Content-Length") != "1":
            self.send_error(400)
            return
        action = self.rfile.read(1)
        if action not in (b"0", b"1"):
            self.send_error(400)
            return
        now = monotonic()
        deadline = self.server.evaluation_deadline
        paused_at, paused_seconds = self.server.evaluation_pause
        if (
            deadline is None
            or self.server.evaluation_finished_at is not None
            or evaluation_now(now, (paused_at, paused_seconds)) >= deadline
        ):
            self.send_error(409)
            return
        if action == b"1" and paused_at is None:
            self.server.evaluation_pause = (now, paused_seconds)
        elif action == b"0" and paused_at is not None:
            self.server.evaluation_pause = (None, paused_seconds + now - paused_at)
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
    show_screen("Browser setup")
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
            downloaded = Path.home() / "Downloads" / archive.name
            if not downloaded.is_file():
                locations = ", ".join(str(path) for path in app_locations)
                parser.error(
                    f"Could not find the tool in {locations} or the archive "
                    f"at {archive} or {downloaded}."
                )
            try:
                with TemporaryDirectory(prefix=".netpractice-copy-", dir=project) as staging:
                    staged_archive = Path(staging) / archive.name
                    shutil.copyfile(downloaded, staged_archive)
                    os.link(staged_archive, archive)
                print(f"Copied {downloaded} to {archive}.")
            except FileExistsError:
                if not archive.is_file():
                    parser.error(f"Cannot copy the archive because {archive} already exists.")
            except OSError as error:
                parser.error(f"Could not copy {downloaded} to {archive}: {error}")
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
    print(f"Level {level} · {count} {noun} filled")
    width = max(map(len, values), default=0)
    if values:
        print()
    for field_id, value in values.items():
        print(f"  {field_id:<{width}}  =  {json.dumps(value)}")
    if check:
        print('\nBrowser: ran "Check again".')
    else:
        print('\nBrowser: click "Check again" to verify the configuration.')


def run_training(project, send):
    error = send(start=True)
    if error:
        raise ValueError(error)

    for level in range(1, 11):
        show_screen(f"Training replay · Level {level}/10")
        values = wait_for_fields(project / f"level{level}.json", level)
        if values is None:
            return False
        fill_level(level, values, send, check=True)
        action = "Confirm Level 10" if level == 10 else "Next level"
        instructions = f"{action} · Enter / y to continue, n / q for the menu."
        while True:
            answer = prompt(instructions).lower()
            if answer in ("n", "q"):
                return False
            if answer not in ("", "y"):
                print("Invalid selection.")
                continue
            show_screen(f"Training replay · Level {level}/10 · {action}")
            error = send(level, advance=level < 10)
            if not error:
                break
            print(f"Could not continue\n  {error}")
    return True


def export_level(level, path, send):
    config = send(level, exportConfig=True)
    exported = parse_fields(config)
    downloads = Path.home() / "Downloads"
    downloads.mkdir(exist_ok=True)
    source = downloads / f"{path.stem}-{uuid4().hex}.json"
    with source.open("x", encoding="utf-8") as output:
        output.write(config)

    overwrite = path.exists() or path.is_symlink()
    if overwrite:
        try:
            existing = fields(path)
        except (OSError, ValueError) as error:
            print(f"Could not compare {path.name}: {error}")
            print(f"Export kept at {source}.")
            return
        print(f"Comparing with {path.name} in the project root.")
        if existing == exported:
            source.unlink()
            print("All field values match. Export skipped.")
            return

        print("\nChanged fields\n")
        for name in sorted(existing.keys() | exported.keys()):
            if existing.get(name) == exported.get(name):
                continue
            before = json.dumps(existing[name]) if name in existing else "(missing)"
            after = json.dumps(exported[name]) if name in exported else "(missing)"
            print(f"  {name}: {before} → {after}")
        print()
        if choose("Overwrite existing file", "Cancel") == 2:
            source.unlink()
            print("Export cancelled.")
            return
        if not path.exists() or fields(path) != existing:
            print(f"{path.name} changed during review. Export kept at {source}.")
            return
        show_screen(f"Level {level} · Replace exported JSON")

    flags = "-fT" if overwrite else "-nT"
    subprocess.run(["mv", flags, "--", source, path], check=True)
    if source.exists():
        print(f"{path.name} already exists. Export kept in ~/Downloads/{source.name}.")
    else:
        print(f"Level {level} · JSON exported\n\n  {path}")


def browse_levels(project, navigate, send):
    while True:
        show_screen("Browse levels")
        instructions = "Enter a level (1–10), or press Enter for the main menu."
        level = prompt(instructions)
        while level and not re.fullmatch(r"[1-9]|10", level):
            print("Invalid level.")
            level = prompt(instructions)
        if not level:
            return
        level = int(level)
        show_screen(f"Browse levels · Level {level}")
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
            action = "Import JSON file" if choice == 1 else "Export JSON file"
            show_screen(f"Level {level} · {action}")
            try:
                if choice == 2:
                    export_level(level, path, send)
                else:
                    fill_level(level, fields(path), send)
            except FileNotFoundError:
                print(f"Missing file: {path.name}")
            except (OSError, ValueError, subprocess.CalledProcessError) as err:
                print(f"Error: {err}")
            print()


def wait_for_evaluation(server, deadline: float) -> str:
    shown_level = None
    try:
        while True:
            level = server.evaluation_level
            if level is not None and level != shown_level:
                show_screen(f"Timed evaluation · Level {level}")
                print("Press Ctrl+C to end the evaluation early.", flush=True)
                shown_level = level
            remaining = deadline - evaluation_now(monotonic(), server.evaluation_pause)
            if remaining <= 0:
                return "Time over."
            if server.evaluation_ended.wait(min(0.5, remaining)):
                return "Evaluation completed."
    except KeyboardInterrupt:
        return "Evaluation cancelled."


def show_evaluation_results(
    rounds: list[tuple[int, float]], started_at: float, finished_at: float
) -> None:
    show_screen("Timed evaluation · Results")
    print("  Round   Level    Elapsed")
    for index, (level, opened_at) in enumerate(rounds):
        round_started = opened_at if index else started_at
        round_ended = rounds[index + 1][1] if index + 1 < len(rounds) else finished_at
        elapsed = int(round_ended - started_at) - int(round_started - started_at)
        minutes, seconds = divmod(elapsed, 60)
        print(f"  {index + 1:>5}   {level:>5}    {minutes} min {seconds:02d} sec")
    minutes, seconds = divmod(int(finished_at - started_at), 60)
    print(f"\n  Total: {minutes} min {seconds:02d} sec\n")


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
    server.evaluation_ended = Event()
    server.evaluation_deadline = None
    server.evaluation_pause = (None, 0.0)
    server.evaluation_level = None
    server.evaluation_rounds = []
    server.evaluation_finished_at = None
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
        if payload.get("exportConfig"):
            if result["message"]:
                raise ValueError(result["message"])
            if "config" not in result:
                raise ValueError("The browser returned no JSON configuration.")
            return result["config"]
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
        print(f"Browser URL\n  {url}\n", flush=True)
        browser_choice = choose("Open a dedicated browser window", "Open manually")
        show_screen("Dedicated browser window" if browser_choice == 1 else "Manual browser setup")
        print(f"Browser URL\n  {url}\n", flush=True)
        if browser_choice == 1:
            browser.enter_context(open_browser(url, notify_closed))
        else:
            print("Please open the URL above in your preferred browser.")
        print(f"Default Training username: {username}\n")
        print("Waiting for the browser to connect...", flush=True)
        server.browser_connected.wait()
        connection_watcher.start()
        notice = "Browser connected."
        while True:
            show_screen("Main menu")
            if notice:
                print(notice, end="\n\n")
            notice = ""
            choice = choose(
                "Refresh browser and return to the start screen",
                "Replay Training JSON files", "Browse levels",
                "Start timed evaluation", "Quit",
            )
            if choice == 5:
                show_screen("Exiting NetPractice Tester")
                return
            try:
                server.evaluation_deadline = None
                if choice == 1:
                    show_screen("Refresh browser")
                    error = send(refreshHome=True)
                    if error:
                        raise ValueError(error)
                    notice = "Browser returned to the start screen."
                    continue
                if choice == 2:
                    while run_training(project, send):
                        show_screen("Training replay · Completed")
                        print("All 10 levels completed.\n")
                        if choose("Restart from Level 1", "Return to the start screen") == 2:
                            notice = "All 10 levels completed."
                            break
                        show_screen("Restarting Training replay")
                        navigate("/")
                elif choice == 3:
                    browse_levels(project, navigate, send)
                else:
                    show_screen("Timed evaluation")
                    navigate("/")
                    server.evaluation_ended.clear()
                    server.evaluation_level = None
                    server.evaluation_rounds = []
                    server.evaluation_finished_at = None
                    server.evaluation_pause = (None, 0.0)
                    error = send(evaluation=True)
                    if error:
                        raise ValueError(error)
                    deadline = server.evaluation_deadline
                    result = wait_for_evaluation(server, deadline)
                    notice = result
                    if result == "Time over.":
                        continue
                    server.evaluation_deadline = None
                    if server.evaluation_finished_at is not None:
                        show_evaluation_results(
                            server.evaluation_rounds,
                            deadline - EVALUATION_SECONDS,
                            server.evaluation_finished_at,
                        )
                        while prompt("Press Enter to return to the tester menu."):
                            pass
                        continue
                navigate("/")
            except ValueError as err:
                notice = f"Error: {err}\nPlease open {url} to return to the start screen."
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
