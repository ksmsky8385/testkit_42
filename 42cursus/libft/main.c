#include "libft.h"

#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static unsigned int checks;
static unsigned int failures;

static const char *result(int ok)
{
    ++checks;
    if (!ok)
        ++failures;
    return ok ? "PASS" : "FAIL";
}

static void number(const char *label, long long expected, long long actual)
{
    printf("[%s] %s | expected=%lld actual=%lld\n",
        result(expected == actual), label, expected, actual);
}

static void print_bytes(const void *data, size_t length)
{
    const unsigned char *bytes = data;

    if (!data)
    {
        fputs("NULL", stdout);
        return;
    }
    putchar('"');
    for (size_t i = 0; i < length; ++i)
    {
        unsigned char c = bytes[i];

        if (c == '\n')
            fputs("\\n", stdout);
        else if (c == '"' || c == '\\')
            printf("\\%c", c);
        else if (c >= 32 && c <= 126)
            putchar(c);
        else
            printf("\\x%02X", (unsigned int)c);
    }
    putchar('"');
}

static void bytes(const char *label, const void *expected, size_t expected_len,
    const void *actual, size_t actual_len)
{
    int ok = expected_len == actual_len && (expected == NULL) == (actual == NULL)
        && (!actual || memcmp(expected, actual, actual_len) == 0);

    printf("[%s] %s | expected=", result(ok), label);
    print_bytes(expected, expected_len);
    fputs(" actual=", stdout);
    print_bytes(actual, actual_len);
    putchar('\n');
}

static void string(const char *label, const char *expected, const char *actual)
{
    bytes(label, expected, expected ? strlen(expected) : 0,
        actual, actual ? strlen(actual) : 0);
}

static void owned(const char *label, const char *expected, char *actual)
{
    string(label, expected, actual);
    free(actual);
}

static void pointer(const char *label, const void *expected, const void *actual)
{
    printf("[%s] %s | expected=%p actual=%p\n",
        result(expected == actual), label, (void *)expected, (void *)actual);
}

#define EXPECT(expected, call) number(#call, (expected), (call))
#define OWNED(expected, call) owned(#call, (expected), (call))

static int sign(int value)
{
    return (value > 0) - (value < 0);
}

static void part1(void)
{
    char buffer[8];
    const char banana[] = "banana";
    const unsigned char raw[] = {0, 0xff, 'A'};
    unsigned char zeros[6] = {0};
    void *allocation;
    void *zero_size;
    char *duplicate;

    puts("\n=== Part 1 | Libc functions ===");
    EXPECT(1, ft_isalpha('Z'));
    EXPECT(0, ft_isalpha('9'));
    EXPECT(1, ft_isdigit('0'));
    EXPECT(0, ft_isdigit('/'));
    EXPECT(1, ft_isalnum('8'));
    EXPECT(1, ft_isalnum('q'));
    EXPECT(0, ft_isalnum('_'));
    EXPECT(1, ft_isascii(127));
    EXPECT(0, ft_isascii(128));
    EXPECT(1, ft_isprint(' '));
    EXPECT(0, ft_isprint(127));
    EXPECT(0, ft_strlen(""));
    EXPECT(3, ft_strlen("abc\0def"));
    memcpy(buffer, "abcdef", 7);
    pointer("ft_memset(buffer, 0x141, 2) returns buffer", buffer,
        ft_memset(buffer, 0x141, 2));
    bytes("ft_memset buffer", "AAcdef", 7, buffer, 7);
    ft_bzero(buffer + 1, 2);
    bytes("ft_bzero(buffer + 1, 2)", "A\0\0def", 7, buffer, 7);
    pointer("ft_memcpy(buffer, raw, 3) returns buffer", buffer,
        ft_memcpy(buffer, raw, 3));
    bytes("ft_memcpy copies embedded NUL", raw, 3, buffer, 3);
    memcpy(buffer, "abcdef", 7);
    pointer("ft_memmove(buffer + 2, buffer, 4) returns destination", buffer + 2,
        ft_memmove(buffer + 2, buffer, 4));
    bytes("ft_memmove overlap to the right", "ababcd", 7, buffer, 7);
    memcpy(buffer, "abcdef", 7);
    ft_memmove(buffer, buffer + 2, 4);
    bytes("ft_memmove overlap to the left", "cdefef", 7, buffer, 7);
    memcpy(buffer, "abcdef", 7);
    EXPECT(5, ft_strlcpy(buffer, "hello", 3));
    bytes("ft_strlcpy truncation and untouched tail", "he\0def", 7, buffer, 7);
    EXPECT(5, ft_strlcpy(buffer, "hello", 0));
    bytes("ft_strlcpy size 0", "he\0def", 7, buffer, 7);
    memcpy(buffer, "ab", 3);
    EXPECT(6, ft_strlcat(buffer, "cdef", 5));
    bytes("ft_strlcat truncated output", "abcd", 5, buffer, 5);
    EXPECT(4, ft_strlcat(buffer, "XY", 2));
    bytes("ft_strlcat destination already fills size", "abcd", 5, buffer, 5);
    EXPECT('A', ft_toupper('a'));
    EXPECT('7', ft_toupper('7'));
    EXPECT('z', ft_tolower('Z'));
    EXPECT('!', ft_tolower('!'));
    pointer("ft_strchr(banana, 'a') -> offset 1", banana + 1, ft_strchr(banana, 'a'));
    pointer("ft_strchr(banana, '\\0') -> offset 6", banana + 6, ft_strchr(banana, 0));
    pointer("ft_strchr(banana, 'z')", NULL, ft_strchr(banana, 'z'));
    pointer("ft_strrchr(banana, 'a') -> offset 5", banana + 5, ft_strrchr(banana, 'a'));
    pointer("ft_strrchr(banana, '\\0') -> offset 6", banana + 6, ft_strrchr(banana, 0));
    EXPECT(0, sign(ft_strncmp("abc", "abd", 2)));
    EXPECT(-1, sign(ft_strncmp("abc", "abd", 3)));
    EXPECT(1, sign(ft_strncmp("\xff", "\x01", 1)));
    pointer("ft_memchr(raw, 0xff, 3) -> offset 1", raw + 1, ft_memchr(raw, 0xff, 3));
    pointer("ft_memchr(raw, 0xff, 1)", NULL, ft_memchr(raw, 0xff, 1));
    EXPECT(1, sign(ft_memcmp(raw + 1, raw, 1)));
    EXPECT(0, sign(ft_memcmp(raw + 1, raw, 0)));
    pointer("ft_strnstr(banana, \"ana\", 4) -> offset 1", banana + 1,
        ft_strnstr(banana, "ana", 4));
    pointer("ft_strnstr(banana, \"ana\", 3)", NULL, ft_strnstr(banana, "ana", 3));
    pointer("ft_strnstr(banana, \"\", 0) -> offset 0", banana, ft_strnstr(banana, "", 0));
    EXPECT(-42, ft_atoi(" \t\n-42xyz"));
    EXPECT(0, ft_atoi("+-42"));
    EXPECT(0, ft_atoi(""));
    allocation = ft_calloc(3, 2);
    bytes("ft_calloc(3, 2)", zeros, sizeof zeros, allocation,
        allocation ? sizeof zeros : 0);
    free(allocation);
    allocation = ft_calloc(0, 2);
    zero_size = ft_calloc(2, 0);
    EXPECT(1, allocation != NULL);
    EXPECT(1, zero_size != NULL);
    EXPECT(1, allocation != zero_size);
    if (zero_size != allocation)
        free(zero_size);
    free(allocation);
    allocation = ft_calloc(SIZE_MAX / 2 + 1, 2);
    pointer("ft_calloc multiplication overflow", NULL, allocation);
    free(allocation);
    duplicate = ft_strdup(banana);
    EXPECT(1, duplicate != NULL && duplicate != banana);
    string("ft_strdup(banana)", banana, duplicate);
    if (duplicate != banana)
        free(duplicate);
    OWNED("", ft_strdup(""));
}

static char add_index(unsigned int index, char c)
{
    return (char)(c + index);
}

static void add_index_in_place(unsigned int index, char *c)
{
    *c = add_index(index, *c);
}

static void split_case(const char *label, const char *input,
    const char *const *expected, size_t expected_count)
{
    char **words = ft_split(input, ',');
    size_t count = 0;

    if (words)
    {
        while (words[count])
            ++count;
    }
    number(label, 1, words != NULL);
    number("ft_split token count", expected_count, count);
    for (size_t i = 0; i < count; ++i)
    {
        char token[64];

        snprintf(token, sizeof token, "ft_split token[%zu]", i);
        string(token, i < expected_count ? expected[i] : NULL, words[i]);
        free(words[i]);
    }
    free(words);
}

enum fd_call { PUTCHAR, PUTSTR, PUTENDL, PUTNBR };

static void fd_case(enum fd_call call, const char *label,
    const char *expected, int n, char *s)
{
    int ends[2];
    char captured[128];
    size_t length = 0;
    ssize_t count;

    if (pipe(ends) == -1)
    {
        perror("pipe");
        number(label, 1, 0);
        return;
    }
    switch (call)
    {
        case PUTCHAR: ft_putchar_fd((char)n, ends[1]); break;
        case PUTSTR: ft_putstr_fd(s, ends[1]); break;
        case PUTENDL: ft_putendl_fd(s, ends[1]); break;
        case PUTNBR: ft_putnbr_fd(n, ends[1]); break;
    }
    close(ends[1]);
    while (length < sizeof captured)
    {
        count = read(ends[0], captured + length, sizeof captured - length);
        if (count < 0)
        {
            perror("read");
            number(label, 1, 0);
            break;
        }
        if (count == 0)
            break;
        length += (size_t)count;
    }
    close(ends[0]);
    bytes(label, expected, strlen(expected), captured, length);
}

static void part2(void)
{
    char indexed[] = "abc";
    char int_min[32];
    char int_max[32];
    const char *const tokens[] = {"alpha", "beta"};
    const char *const single[] = {"abc"};

    puts("\n=== Part 2 | Additional functions ===");
    OWNED("cdef", ft_substr("abcdef", 2, SIZE_MAX));
    OWNED("", ft_substr("abcdef", 99, 3));
    OWNED("abcd", ft_strjoin("ab", "cd"));
    OWNED("end", ft_strjoin("", "end"));
    OWNED("hello", ft_strtrim("xyhelloyx", "xy"));
    OWNED("", ft_strtrim("xyyx", "xy"));
    split_case("ft_split(\",alpha,,beta,\", ',') allocated",
        ",alpha,,beta,", tokens, 2);
    split_case("ft_split(\",,,\", ',') allocated", ",,,", NULL, 0);
    split_case("ft_split(\"abc\", ',') allocated", "abc", single, 1);
    snprintf(int_min, sizeof int_min, "%d", INT_MIN);
    snprintf(int_max, sizeof int_max, "%d", INT_MAX);
    OWNED("0", ft_itoa(0));
    OWNED(int_min, ft_itoa(INT_MIN));
    OWNED(int_max, ft_itoa(INT_MAX));
    OWNED("ace", ft_strmapi("abc", add_index));
    OWNED("", ft_strmapi("", add_index));
    ft_striteri(indexed, add_index_in_place);
    string("ft_striteri(\"abc\", add_index_in_place)", "ace", indexed);
    fd_case(PUTCHAR, "ft_putchar_fd('Z', fd)", "Z", 'Z', NULL);
    fd_case(PUTSTR, "ft_putstr_fd(\"hello\", fd)", "hello", 0, "hello");
    fd_case(PUTSTR, "ft_putstr_fd(\"\", fd)", "", 0, "");
    fd_case(PUTENDL, "ft_putendl_fd(\"hello\", fd)", "hello\n", 0, "hello");
    fd_case(PUTENDL, "ft_putendl_fd(\"\", fd)", "\n", 0, "");
    fd_case(PUTNBR, "ft_putnbr_fd(INT_MIN, fd)", int_min, INT_MIN, NULL);
    fd_case(PUTNBR, "ft_putnbr_fd(0, fd)", "0", 0, NULL);
}

static int deleted;

static void delete_int(void *value)
{
    ++deleted;
    free(value);
}

static void increment(void *value)
{
    ++*(int *)value;
}

static void *double_int(void *value)
{
    int *copy = malloc(sizeof *copy);

    if (copy)
        *copy = 2 * *(int *)value;
    return copy;
}

static t_list *new_int(int value)
{
    int *content = malloc(sizeof *content);
    t_list *node;

    if (!content)
        return NULL;
    *content = value;
    node = ft_lstnew(content);
    if (!node)
        free(content);
    return node;
}

static void part3(void)
{
    t_list *head;
    t_list *middle;
    t_list *tail;
    t_list *mapped;
    t_list *node;
    int value = 42;

    puts("\n=== Part 3 | Linked list ===");
    EXPECT(0, ft_lstsize(NULL));
    pointer("ft_lstlast(NULL)", NULL, ft_lstlast(NULL));
    node = ft_lstnew(&value);
    number("ft_lstnew(&value) allocated", 1, node != NULL);
    if (node)
    {
        pointer("ft_lstnew keeps content pointer", &value, node->content);
        pointer("ft_lstnew initializes next", NULL, node->next);
        free(node);
    }
    head = new_int(1);
    middle = new_int(2);
    tail = new_int(3);
    node = new_int(99);
    number("allocate four list nodes", 1, head && middle && tail && node);
    if (!head || !middle || !tail || !node)
    {
        ft_lstclear(&head, delete_int);
        ft_lstclear(&middle, delete_int);
        ft_lstclear(&tail, delete_int);
        ft_lstclear(&node, delete_int);
        return;
    }
    ft_lstdelone(node, delete_int);
    number("ft_lstdelone calls delete once", 1, deleted);

    node = NULL;
    ft_lstadd_back(&node, middle);
    pointer("ft_lstadd_back on empty list", middle, node);
    ft_lstadd_front(&node, head);
    pointer("ft_lstadd_front updates head", head, node);
    pointer("ft_lstadd_front links old head", middle, head->next);
    ft_lstadd_back(&node, tail);
    pointer("ft_lstadd_back links tail", tail, middle->next);
    EXPECT(3, ft_lstsize(node));
    pointer("ft_lstlast returns tail", tail, ft_lstlast(node));

    ft_lstiter(node, increment);
    number("ft_lstiter first", 2, *(int *)head->content);
    number("ft_lstiter second", 3, *(int *)middle->content);
    number("ft_lstiter third", 4, *(int *)tail->content);
    mapped = ft_lstmap(node, double_int, delete_int);
    number("ft_lstmap length", 3, ft_lstsize(mapped));
    t_list *original = node;
    t_list *copy = mapped;

    for (int i = 0; i < 3 && original && copy; ++i)
    {
        number("ft_lstmap new node and content", 1,
            copy != original && copy->content && copy->content != original->content);
        number("ft_lstmap doubled value", 4 + 2 * i,
            copy->content ? *(int *)copy->content : INT_MIN);
        number("ft_lstmap original value", 2 + i, *(int *)original->content);
        original = original->next;
        copy = copy->next;
    }
    ft_lstclear(&mapped, delete_int);
    ft_lstclear(&node, delete_int);
    pointer("ft_lstclear resets mapped head", NULL, mapped);
    pointer("ft_lstclear resets original head", NULL, node);
    number("ft_lstclear calls delete for all six elements", 7, deleted);
}

int main(void)
{
    setvbuf(stdout, NULL, _IOLBF, 0);
    part1();
    part2();
    part3();
    printf("\nSummary | %u passed, %u failed, %u total\n",
        checks - failures, failures, checks);
    return failures ? EXIT_FAILURE : EXIT_SUCCESS;
}
