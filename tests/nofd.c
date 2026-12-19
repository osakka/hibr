/* A box without the usual ways to list descriptors, for the suites: with
   LD_PRELOAD into the shell under test, HIBR_NOFD names what is taken away
   -- `range` (close_range(2) answers ENOSYS), `proc` (/proc/self/fd cannot
   be opened) and `dev` (/dev/fd cannot be opened), comma separated. Every
   other call is untouched (Gitea #726). */
#define _GNU_SOURCE
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>

/* Whether HIBR_NOFD names what. */
static int nf_off(const char *what)
{
	const char *e = getenv("HIBR_NOFD");

	return e && strstr(e, what);
}

/* opendir, refused for the folders taken away. */
DIR *opendir(const char *path)
{
	DIR *(*real)(const char *) = (DIR *(*)(const char *))dlsym(RTLD_NEXT, "opendir");

	if ((nf_off("proc") && !strcmp(path, "/proc/self/fd")) ||
	    (nf_off("dev") && !strcmp(path, "/dev/fd"))) {
		errno = ENOENT;
		return 0;
	}
	return real(path);
}

/* syscall, with close_range taken away when asked. */
long syscall(long n, ...)
{
	long (*real)(long, ...) = (long (*)(long, ...))dlsym(RTLD_NEXT, "syscall");
	va_list ap;
	long a, b, c;

	if (n == SYS_close_range && nf_off("range")) {
		errno = ENOSYS;
		return -1;
	}
	va_start(ap, n);
	a = va_arg(ap, long);
	b = va_arg(ap, long);
	c = va_arg(ap, long);
	va_end(ap);
	return real(n, a, b, c);
}
