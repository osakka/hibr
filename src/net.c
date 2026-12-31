#define _GNU_SOURCE
#include "pri.h"
#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifdef HIBR_TLS
#include <dlfcn.h>

#define TLS_CTRL_HOST 55
#define TLS_NAME_HOST 0
#define TLS_VERIFY_PEER 1
/* A server's: ask for a certificate, and refuse a client with none. */
#define TLS_VERIFY_MUST 3
/* X509_NAME_print_ex's RFC 2253 form, every odd byte escaped, and a memory
   BIO's BIO_ctrl for where its bytes are. */
#define TLS_RFC2253 0x1110317UL
#define TLS_BIO_INFO 3
#define TLS_X509_OK 0
#ifndef HIBR_TLSHS
#define HIBR_TLSHS 10
#endif

struct tlsapi {
	void *(*meth)(void);
	void *(*ctx_new)(void *);
	int (*ctx_paths)(void *);
	int (*ctx_loadv)(void *, const char *, const char *);
	void *(*new)(void *);
	int (*set_fd)(void *, int);
	long (*ctrl)(void *, int, long, void *);
	void (*set_verify)(void *, int, void *);
	int (*set1_host)(void *, const char *);
	int (*connect)(void *);
	long (*verify_result)(const void *);
	int (*read)(void *, void *, int);
	int (*pending)(const void *);
	int (*haspending)(const void *);
	int (*write)(void *, const void *, int);
	int (*geterr)(const void *, int);
	int (*shutdown)(void *);
	unsigned long (*err_get)(void);
	const char *(*err_str)(unsigned long);
	void *(*smeth)(void);
	int (*usecert)(void *, const char *);
	int (*usekey)(void *, const char *, int);
	int (*checkkey)(const void *);
	int (*accept)(void *);
	void (*ctx_free)(void *);
	void *(*peercert)(const void *);
	void *(*subject)(const void *);
	void *(*bio_mem)(void);
	void *(*bio_new)(void *);
	long (*bio_ctrl)(void *, int, long, void *);
	int (*bio_free)(void *);
	int (*name_print)(void *, const void *, int, unsigned long);
};

struct tlsapi tls;
void *tls_lib;
int tls_tried;

/* Bind one symbol from libssl. */
void *tls_sym(void *h, const char *nm, int *bad)
{
	void *p = dlsym(h, nm);

	if (!p) {
		lg(HIBR_LERR, "libssl has no %s", nm);
		*bad = 1;
	}
	return p;
}

/* Load libssl on first use so a shell that never speaks TLS never pays.
   Tried once: a missing library does not get rediscovered on every /dev/tls
   open, which would otherwise mean a repeated failed dlopen (three of them,
   on macOS) per connection attempt rather than one clean "unavailable".

   macOS has no bare libssl.dylib to fall back to the way Linux has a bare
   libssl.so: the system's own /usr/lib/libssl.dylib (and libcrypto.dylib)
   is an unversioned stub with no stable ABI that Apple's own dyld refuses
   to load into third-party code at all past a point -- "invalid dylib
   load", a hard abort, not a graceful dlopen failure -- confirmed against
   Apple's own developer forums, not assumed. So only Homebrew's own
   versioned openssl@3 is tried, by full path (it is keg-only, not linked
   into /opt/homebrew/lib or /usr/local/lib), and nothing named just
   "libssl.dylib" is ever attempted there. */
int tls_load(void)
{
	int bad = 0;
#ifdef __APPLE__
	const char *names[] = {
		"/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
		"/usr/local/opt/openssl@3/lib/libssl.3.dylib", 0
	};
#else
	const char *names[] = { "libssl.so.3", "libssl.so.4", "libssl.so.1.1",
		"libssl.so", 0 };
#endif
	int i;

	if (tls_lib)
		return HIBR_OK;
	if (tls_tried)
		return HIBR_FAIL;
	tls_tried = 1;
	for (i = 0; names[i]; i++) {
		tls_lib = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
		if (tls_lib)
			break;
	}
	if (!tls_lib) {
		lg(HIBR_LERR, "cannot load libssl: %s", dlerror());
		return HIBR_FAIL;
	}
	tls.meth = tls_sym(tls_lib, "TLS_client_method", &bad);
	tls.ctx_new = tls_sym(tls_lib, "SSL_CTX_new", &bad);
	tls.ctx_paths = tls_sym(tls_lib, "SSL_CTX_set_default_verify_paths", &bad);
	tls.new = tls_sym(tls_lib, "SSL_new", &bad);
	tls.set_fd = tls_sym(tls_lib, "SSL_set_fd", &bad);
	tls.ctrl = tls_sym(tls_lib, "SSL_ctrl", &bad);
	tls.set_verify = tls_sym(tls_lib, "SSL_set_verify", &bad);
	tls.set1_host = tls_sym(tls_lib, "SSL_set1_host", &bad);
	tls.connect = tls_sym(tls_lib, "SSL_connect", &bad);
	tls.verify_result = tls_sym(tls_lib, "SSL_get_verify_result", &bad);
	tls.read = tls_sym(tls_lib, "SSL_read", &bad);
	tls.pending = dlsym(tls_lib, "SSL_pending");
	tls.haspending = dlsym(tls_lib, "SSL_has_pending");
	tls.write = tls_sym(tls_lib, "SSL_write", &bad);
	tls.geterr = tls_sym(tls_lib, "SSL_get_error", &bad);
	tls.shutdown = tls_sym(tls_lib, "SSL_shutdown", &bad);
	/* Optional, like the error strings. It has been in libssl since long
	   before any version this can load; a library without it cannot
	   honour HIBR_TLS_CAFILE, which tls_relay then says rather than
	   quietly ignoring the variable. */
	tls.ctx_loadv = dlsym(tls_lib, "SSL_CTX_load_verify_locations");
	tls.err_get = dlsym(tls_lib, "ERR_get_error");
	tls.err_str = dlsym(tls_lib, "ERR_reason_error_string");
	if (bad)
		return HIBR_FAIL;
	lg(HIBR_LDBG, "libssl loaded on demand");
	return HIBR_OK;
}
#endif

/* Move a descriptor out of the way of the usual redirections. */
int fd_high(int fd)
{
	int n;

	if (fd < 0 || fd > 9)
		return fd;
	n = fcntl(fd, F_DUPFD, 10);
	if (n < 0)
		return fd;
	close(fd);
	return n;
}

/* A socket the shell's own net builtins make is the script's, and no program
   it starts takes it along: the desktop's control socket was inherited by
   every program run in a terminal window, and a connect that reached one of
   those copies was accepted by nobody (Gitea #411) -- and a connection
   accepted from an app's own process (ADR 0050), or made by `connect`, held
   by any program started after it, never ended for its peer however the
   script that owned it went. So listening sockets, accepted connections and
   `connect`'s are close-on-exec; a program that is meant to have one gets it
   through a redirection, whose dup2 clears the flag, and the process a
   `listen -f` forks keeps it, since close-on-exec acts only at exec. */
int net_noinherit(int fd)
{
	if (fd >= 0)
		fcntl(fd, F_SETFD, FD_CLOEXEC);
	return fd;
}

/* Split host and port out of a virtual path segment. */
int net_split(const char *p, str *host, str *port)
{
	const char *sl = strchr(p, '/');

	if (!sl || !sl[1])
		return HIBR_FAIL;
	s_init(host);
	s_init(port);
	s_add(host, p, (size_t)(sl - p));
	s_cat(port, sl + 1);
	return HIBR_OK;
}

/* HIBR_CONNTIMEO in milliseconds, one reading for the shell and every
   module (Gitea #354): dflt when unset or not a whole number, 0 -- no bound
   -- for 0 or less, and at most an hour, where a larger value used to turn
   the bound off. Read from the environment the way HIBR_TLS_INSECURE is,
   so it reaches a module and a child as well. */
long hibr_conntimeo(long dflt)
{
	const char *p = getenv("HIBR_CONNTIMEO");
	char *end;
	long v;

	if (!p || !*p)
		return dflt;
	v = strtol(p, &end, 10);
	if (*end)
		return dflt;
	if (v <= 0)
		return 0;
	return v > 3600000 ? 3600000 : v;
}

/* The connect bound for the shell's own sockets: none unless asked for. */
int net_timeo(void)
{
	return (int)hibr_conntimeo(0);
}

/* Connect an AF_UNIX socket within ms milliseconds, retrying the connect itself: a full backlog answers EAGAIN at once, and a poll then reads as connected to nothing (Gitea #466; hold's hd_dial is the same call). */
int hibr_uconn(int fd, const struct sockaddr *sa, unsigned n, long ms)
{
	struct timespec t0, now;
	int fl, e;
	long el;

	fl = fcntl(fd, F_GETFL, 0);
	if (fl < 0 || fcntl(fd, F_SETFL, fl | O_NONBLOCK) < 0)
		return connect(fd, sa, n);
	clock_gettime(CLOCK_MONOTONIC, &t0);
	for (;;) {
		if (connect(fd, sa, n) == 0) {
			fcntl(fd, F_SETFL, fl);
			return 0;
		}
		e = errno;
		if (e == EINTR)
			continue;
		if (e == EISCONN) {
			fcntl(fd, F_SETFL, fl);
			return 0;
		}
		if (e != EAGAIN && e != EINPROGRESS && e != EALREADY) {
			fcntl(fd, F_SETFL, fl);
			errno = e;
			return -1;
		}
		clock_gettime(CLOCK_MONOTONIC, &now);
		el = (now.tv_sec - t0.tv_sec) * 1000 +
		     (now.tv_nsec - t0.tv_nsec) / 1000000;
		if (el >= ms) {
			fcntl(fd, F_SETFL, fl);
			lg(HIBR_LDBG, "connect gave up after %ld ms", ms);
			errno = ETIMEDOUT;
			return -1;
		}
		poll(0, 0, ms - el < 20 ? (int)(ms - el) : 20);
	}
}

/* Connect, giving up after HIBR_CONNTIMEO when it is set.
   Reaches every connect this shell makes through net_dial and net_unix:
   /dev/tcp, /dev/udp, /dev/unix, /dev/tls, the `connect` builtin and the
   TLS relay's own socket. `listen`'s in-use probe does its own connect and
   deliberately keeps the blocking answer.
   A socket that is listening with a full accept queue and nobody accepting
   is the case this exists for -- connect blocks there, where a stale socket
   file fails at once with ECONNREFUSED. The deadline is wall-clock, not a
   count of rounds, because every blocking call here can be interrupted and
   restarting the wait per signal would make the bound meaningless; and
   SO_ERROR is asked after poll says writable, because a refused connect
   becomes writable too and taking that for success hands back a dead
   descriptor whose first write fails from nowhere. */
int net_conn(int fd, const struct sockaddr *sa, socklen_t n)
{
	int ms = net_timeo(), fl, e = 0, r;
	socklen_t el = sizeof e;
	struct timespec t0, now;
	struct pollfd pf;
	long left;

	if (ms <= 0)
		return connect(fd, sa, n);
	if (sa->sa_family == AF_UNIX)
		return hibr_uconn(fd, sa, n, ms);
	fl = fcntl(fd, F_GETFL, 0);
	if (fl < 0 || fcntl(fd, F_SETFL, fl | O_NONBLOCK) < 0)
		return connect(fd, sa, n);
	r = connect(fd, sa, n);
	if (r < 0 && errno != EINPROGRESS) {
		e = errno;
		fcntl(fd, F_SETFL, fl);
		errno = e;
		return -1;
	}
	if (r == 0) {
		fcntl(fd, F_SETFL, fl);
		return 0;
	}
	clock_gettime(CLOCK_MONOTONIC, &t0);
	pf.fd = fd;
	pf.events = POLLOUT;
	for (;;) {
		clock_gettime(CLOCK_MONOTONIC, &now);
		left = ms - ((now.tv_sec - t0.tv_sec) * 1000 +
			     (now.tv_nsec - t0.tv_nsec) / 1000000);
		if (left <= 0) {
			fcntl(fd, F_SETFL, fl);
			lg(HIBR_LDBG, "connect gave up after %d ms", ms);
			errno = ETIMEDOUT;
			return -1;
		}
		r = poll(&pf, 1, (int)left);
		if (r > 0)
			break;
		if (r == 0)
			continue;
		if (errno == EINTR)
			continue;
		e = errno;
		fcntl(fd, F_SETFL, fl);
		errno = e;
		return -1;
	}
	if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &e, &el) < 0)
		e = errno;
	fcntl(fd, F_SETFL, fl);
	if (e) {
		errno = e;
		return -1;
	}
	return 0;
}

/* Open a client connection to a host and service. */
int net_dial(const char *host, const char *port, int udp)
{
	struct addrinfo hint, *res, *a;
	int fd = -1, rc;

	memset(&hint, 0, sizeof hint);
	hint.ai_family = AF_UNSPEC;
	hint.ai_socktype = udp ? SOCK_DGRAM : SOCK_STREAM;
	rc = getaddrinfo(host, port, &hint, &res);
	if (rc) {
		lg(HIBR_LERR, "%s:%s: %s", host, port, gai_strerror(rc));
		return -1;
	}
	for (a = res; a; a = a->ai_next) {
		fd = socket(a->ai_family, a->ai_socktype, a->ai_protocol);
		if (fd < 0)
			continue;
		if (net_conn(fd, a->ai_addr, a->ai_addrlen) == 0)
			break;
		close(fd);
		fd = -1;
	}
	freeaddrinfo(res);
	if (fd < 0)
		lg(HIBR_LERR, "connect %s:%s: %s", host, port, strerror(errno));
	else
		lg(HIBR_LDBG, "connected to %s:%s on fd %d", host, port, fd);
	return fd_high(fd);
}

/* Open a listening socket on a service: PORT on every IPv4 address, or ADDR:PORT and [V6ADDR]:PORT on that one. */
int net_bind(const char *spec, int udp)
{
	struct addrinfo hint, *res, *a;
	int fd = -1, on = 1, rc;
	const char *port = spec, *c = strrchr(spec, ':');
	str host;

	s_init(&host);
	memset(&hint, 0, sizeof hint);
	hint.ai_family = AF_INET;
	if (c) {
		port = c + 1;
		if (*spec == '[' && c > spec && c[-1] == ']')
			s_add(&host, spec + 1, c - spec - 2);
		else
			s_add(&host, spec, c - spec);
		hint.ai_family = AF_UNSPEC;
	}
	hint.ai_socktype = udp ? SOCK_DGRAM : SOCK_STREAM;
	hint.ai_flags = AI_PASSIVE | (host.n ? AI_NUMERICHOST : 0);
	rc = getaddrinfo(host.n ? host.p : 0, port, &hint, &res);
	s_free(&host);
	if (rc) {
		lg(HIBR_LERR, "listen on %s: %s", spec, gai_strerror(rc));
		return -1;
	}
	for (a = res; a; a = a->ai_next) {
		fd = socket(a->ai_family, a->ai_socktype, a->ai_protocol);
		if (fd < 0)
			continue;
		setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
		if (bind(fd, a->ai_addr, a->ai_addrlen) == 0)
			break;
		close(fd);
		fd = -1;
	}
	freeaddrinfo(res);
	if (fd < 0) {
		lg(HIBR_LERR, "bind %s: %s", port, strerror(errno));
		return -1;
	}
	if (!udp && listen(fd, 16) < 0) {
		lg(HIBR_LERR, "listen %s: %s", port, strerror(errno));
		close(fd);
		return -1;
	}
	lg(HIBR_LDBG, "listening on port %s, fd %d", port, fd);
	return net_noinherit(fd_high(fd));
}

/* Listen on a Unix domain socket at path, readable and writable by its
   owner only. A socket left by a process that has gone is replaced; one
   still answering is not taken. */
int net_bindunix(const char *path)
{
	struct sockaddr_un a;
	int fd, t;
	mode_t um;

	if (strlen(path) >= sizeof a.sun_path) {
		lg(HIBR_LERR, "%s: socket path too long", path);
		return -1;
	}
	memset(&a, 0, sizeof a);
	a.sun_family = AF_UNIX;
	strcpy(a.sun_path, path);
	t = socket(AF_UNIX, SOCK_STREAM, 0);
	if (t >= 0) {
		if (connect(t, (struct sockaddr *)&a, sizeof a) == 0) {
			close(t);
			lg(HIBR_LERR, "listen %s: in use", path);
			return -1;
		}
		close(t);
	}
	unlink(path);
	fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (fd < 0) {
		lg(HIBR_LERR, "listen %s: %s", path, strerror(errno));
		return -1;
	}
	um = umask(077);
	if (bind(fd, (struct sockaddr *)&a, sizeof a) < 0) {
		umask(um);
		lg(HIBR_LERR, "bind %s: %s", path, strerror(errno));
		close(fd);
		return -1;
	}
	umask(um);
	if (listen(fd, 16) < 0) {
		lg(HIBR_LERR, "listen %s: %s", path, strerror(errno));
		close(fd);
		unlink(path);
		return -1;
	}
	lg(HIBR_LDBG, "listening on %s, fd %d", path, fd);
	return net_noinherit(fd_high(fd));
}

char *net_peer(struct sockaddr *sa, socklen_t n);

/* Who is at the other end of an accepted socket: host:port, or for a Unix
   socket uid:N of the connecting process. */
char *net_who(int fd, struct sockaddr *sa, socklen_t n)
{
	str b;

	if (sa->sa_family == AF_UNIX) {
#ifdef SO_PEERCRED
		struct ucred cr;
		socklen_t cl = sizeof cr;

		s_init(&b);
		if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cr, &cl) == 0) {
			s_cat(&b, "uid:");
			s_num(&b, (long)cr.uid);
		} else {
			s_cat(&b, "unknown");
		}
#else
		uid_t u;
		gid_t g;

		s_init(&b);
		if (getpeereid(fd, &u, &g) == 0) {
			s_cat(&b, "uid:");
			s_num(&b, (long)u);
		} else {
			s_cat(&b, "unknown");
		}
#endif
		return b.p;
	}
	return net_peer(sa, n);
}

/* Connect to a Unix domain socket. */
int net_unix(const char *path)
{
	struct sockaddr_un a;
	int fd;

	if (strlen(path) >= sizeof a.sun_path) {
		lg(HIBR_LERR, "%s: socket path too long", path);
		return -1;
	}
	memset(&a, 0, sizeof a);
	a.sun_family = AF_UNIX;
	strcpy(a.sun_path, path);
	fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (fd < 0)
		return -1;
	if (net_conn(fd, (struct sockaddr *)&a, sizeof a) < 0) {
		lg(HIBR_LERR, "connect %s: %s", path, strerror(errno));
		close(fd);
		return -1;
	}
	return fd_high(fd);
}

/* Close the descriptors lo..hi with close_range(2); 1 when it did, 0 when
   the kernel has none or refuses it. An empty range is done. */
static int fd_range(int lo, int hi)
{
	if (lo > hi)
		return 1;
#if defined(__linux__) && defined(SYS_close_range)
	return syscall(SYS_close_range, (unsigned)lo, (unsigned)hi, 0) == 0;
#else
	return 0;
#endif
}

/* Close every descriptor above the standard three but the two kept, as the
   gaps around them; 1 when every gap closed. */
static int fd_gaps(int a, int b)
{
	int k[2], n = 0, lo = 3, i, t;

	if (a > 2)
		k[n++] = a;
	if (b > 2 && b != a)
		k[n++] = b;
	if (n == 2 && k[0] > k[1]) {
		t = k[0];
		k[0] = k[1];
		k[1] = t;
	}
	for (i = 0; i < n; i++) {
		if (!fd_range(lo, k[i] - 1))
			return 0;
		lo = k[i] + 1;
	}
	return fd_range(lo, INT_MAX);
}

/* Close what the descriptor folder at path lists but the two kept; 0 when
   the folder cannot be opened. */
static int fd_listed(const char *path, int a, int b)
{
	DIR *d;
	struct dirent *e;
	vec fds = { 0, 0, 0 };
	size_t i;
	long fd;
	int dfd;

	d = opendir(path);
	if (!d)
		return 0;
	dfd = dirfd(d);
	while ((e = readdir(d))) {
		if (e->d_name[0] < '0' || e->d_name[0] > '9')
			continue;
		fd = atol(e->d_name);
		if (fd > 2 && fd != a && fd != b && fd != dfd)
			v_add(&fds, (void *)fd);
	}
	closedir(d);
	for (i = 0; i < fds.n; i++)
		close((int)(long)fds.p[i]);
	v_free(&fds);
	return 1;
}

/* Close every descriptor but a and b and the standard three, in a freshly
   forked helper, so it holds nobody else's terminal, pipe or socket: a
   relay that kept the shell's descriptors kept every other connection's
   end open, and a pipe's reader never saw its end (Gitea #465). No one
   mounted path is relied on: close_range(2) first, then the descriptor
   folder under /proc or /dev, then every number up to the limit (#726). */
void hibr_closerest(int a, int b)
{
	struct rlimit rl;
	long fd, max;

	if (fd_gaps(a, b))
		return;
	if (fd_listed("/proc/self/fd", a, b) || fd_listed("/dev/fd", a, b))
		return;
	max = getrlimit(RLIMIT_NOFILE, &rl) == 0 && rl.rlim_cur != RLIM_INFINITY ?
		(long)rl.rlim_cur : sysconf(_SC_OPEN_MAX);
	if (max < 0 || max > 1048576)
		max = 1048576;
	for (fd = 3; fd < max; fd++)
		if (fd != a && fd != b)
			close((int)fd);
}

/* Make a relay its own: a session of its own, so the terminal's interrupt
   does not reach it; every signal the shell caught back to its default,
   so a resize or a trap cannot end a transfer; nothing blocked; and only
   its two descriptors open. */
void relay_detach(int a, int b)
{
	struct sigaction sa;
	sigset_t none;
	int i;

	setsid();
	for (i = 1; i < NSIG; i++)
		if (sigaction(i, 0, &sa) == 0 && sa.sa_handler != SIG_IGN &&
		    sa.sa_handler != SIG_DFL)
			signal(i, SIG_DFL);
	signal(SIGINT, SIG_IGN);
	sigemptyset(&none);
	sigprocmask(SIG_SETMASK, &none, 0);
	hibr_closerest(a, b);
}

#ifdef HIBR_TLS
/* A certificate authority file to trust besides the ones the system
   already trusts, or 0 for none. Read from the environment the way
   HIBR_CONNTIMEO is, so it reaches a module and a child alike -- the relay
   below is a forked child, and the dav and vault modules speak through it.
   Empty counts as unset, as it does for HIBR_TLS_INSECURE. */
const char *net_cafile(void)
{
	const char *p = getenv("HIBR_TLS_CAFILE");

	return p && *p ? p : 0;
}

/* Whether HIBR_TLS_INSECURE asks for certificates to go unchecked: set, not empty and not 0. */
int net_insecure(void)
{
	const char *p = getenv("HIBR_TLS_INSECURE");

	return p && *p && strcmp(p, "0");
}

/* The certificate this process shows a server that asks for one, and its key: HIBR_TLS_CERT and HIBR_TLS_KEY, the key in the certificate's own file when only that is named. 0 when none is. */
const char *net_owncert(const char **key)
{
	const char *c = getenv("HIBR_TLS_CERT"), *k = getenv("HIBR_TLS_KEY");

	*key = k && *k ? k : c;
	return c && *c ? c : 0;
}

/* Bind what using a certificate of one's own takes, apart from the rest, so a library missing one never stops a client that has none. */
int tls_loadcert(void)
{
	if (!tls.usecert) {
		tls.usecert = dlsym(tls_lib, "SSL_CTX_use_certificate_chain_file");
		tls.usekey = dlsym(tls_lib, "SSL_CTX_use_PrivateKey_file");
		tls.checkkey = dlsym(tls_lib, "SSL_CTX_check_private_key");
		tls.ctx_free = dlsym(tls_lib, "SSL_CTX_free");
	}
	return tls.usecert && tls.usekey && tls.checkkey && tls.ctx_free ?
		       HIBR_OK : HIBR_FAIL;
}

/* Bind what reading a client's certificate takes: that is asked only of a server told to require one, which then refuses to serve without them. */
int tls_loadpeer(void)
{
	if (!tls.peercert) {
		tls.peercert = dlsym(tls_lib, "SSL_get1_peer_certificate");
		if (!tls.peercert)
			tls.peercert = dlsym(tls_lib, "SSL_get_peer_certificate");
		tls.subject = dlsym(tls_lib, "X509_get_subject_name");
		tls.bio_mem = dlsym(tls_lib, "BIO_s_mem");
		tls.bio_new = dlsym(tls_lib, "BIO_new");
		tls.bio_ctrl = dlsym(tls_lib, "BIO_ctrl");
		tls.bio_free = dlsym(tls_lib, "BIO_free");
		tls.name_print = dlsym(tls_lib, "X509_NAME_print_ex");
	}
	if (tls.ctx_loadv && tls.peercert && tls.subject && tls.bio_mem &&
	    tls.bio_new && tls.bio_ctrl && tls.bio_free && tls.name_print)
		return HIBR_OK;
	lg(HIBR_LERR, "libssl lacks what checking a client's certificate needs");
	return HIBR_FAIL;
}

/* Bind the calls a TLS server needs, apart from the client's, so a library missing one never stops client TLS. */
int tls_loadsrv(void)
{
	if (tls_load() != HIBR_OK)
		return HIBR_FAIL;
	if (!tls.smeth) {
		tls.smeth = dlsym(tls_lib, "TLS_server_method");
		tls.accept = dlsym(tls_lib, "SSL_accept");
	}
	if (!tls.smeth || !tls.accept || tls_loadcert() != HIBR_OK) {
		lg(HIBR_LERR, "libssl lacks what a TLS server needs");
		return HIBR_FAIL;
	}
	return HIBR_OK;
}

/* Why the last server context could not be made, in libssl's words where it has some. */
str tls_srvwhy;

/* A context holding a certificate chain and its key, a server's or (server 0) a client's of its own, or 0 with *why set. */
void *tls_certctx(int server, const char *cert, const char *key, const char **why)
{
	void *ctx = tls.ctx_new(server ? tls.smeth() : tls.meth());
	const char *what = 0, *lib;

	if (!ctx) {
		*why = "cannot make a TLS context";
		return 0;
	}
	if (access(cert, R_OK) || access(key, R_OK)) {
		s_free(&tls_srvwhy);
		s_fmt(&tls_srvwhy, "%s: %s", access(cert, R_OK) ? cert : key,
		      strerror(errno));
		*why = tls_srvwhy.p;
		tls.ctx_free(ctx);
		return 0;
	}
	if (tls.usecert(ctx, cert) != 1)
		what = "the certificate cannot be used";
	else if (tls.usekey(ctx, key, 1) != 1)
		what = "the key cannot be used";
	else if (tls.checkkey(ctx) != 1)
		what = "the key does not match the certificate";
	else
		return ctx;
	lib = tls.err_str && tls.err_get ? tls.err_str(tls.err_get()) : 0;
	s_free(&tls_srvwhy);
	s_fmt(&tls_srvwhy, lib && *lib ? "%s: %s" : "%s", what, lib);
	*why = tls_srvwhy.p;
	tls.ctx_free(ctx);
	return 0;
}

/* Whether a TLS call that answered r <= 0 only wants the socket again (SSL_ERROR_WANT_READ or _WRITE): the event it waited on was a record carrying no data, or the send buffer was full -- not an end. */
int tls_again(void *ssl, int r)
{
	int e = tls.geterr(ssl, r);

	return e == 2 || e == 3;
}

/* Wait until the socket is ready for what a TLS call asked; 0 on an error that is not a signal. */
int tls_wait(int sock, void *ssl, int r)
{
	struct pollfd p;

	p.fd = sock;
	p.events = tls.geterr(ssl, r) == 3 ? POLLOUT : POLLIN;
	while (poll(&p, 1, -1) < 0)
		if (errno != EINTR)
			return 0;
	return 1;
}

/* Pump plaintext between a socket pair and an established TLS connection, draining all libssl holds after each read (a kept connection stranded a record's tail, #223), then end the relay. The socket does not block: a readable socket may hold only a record with no data -- a TLS 1.3 session ticket arriving while a body is sent -- and a blocking SSL_read then waited for data nobody was sending, so the body stopped mid-way. */
void tls_pump(int plain, int sock, void *ssl)
{
	struct pollfd pf[2];
	char *buf;
	long n, off;
	int r;

	buf = xm(HIBR_IOCH);
	fcntl(sock, F_SETFL, fcntl(sock, F_GETFL) | O_NONBLOCK);
	for (;;) {
		pf[0].fd = plain;
		pf[0].events = POLLIN;
		pf[1].fd = sock;
		pf[1].events = POLLIN;
		if (poll(pf, 2, -1) < 0) {
			if (errno == EINTR)
				continue;
			break;
		}
		if (pf[0].revents & (POLLIN | POLLHUP | POLLERR)) {
			n = read(plain, buf, HIBR_IOCH);
			if (n < 0 && errno == EINTR)
				continue;
			if (n <= 0)
				break;
			for (off = 0; off < n;) {
				r = tls.write(ssl, buf + off, (int)(n - off));
				if (r > 0) {
					off += r;
					continue;
				}
				if (!tls_again(ssl, r) || !tls_wait(sock, ssl, r))
					goto done;
			}
		}
		if (pf[1].revents & (POLLIN | POLLHUP | POLLERR)) {
			for (;;) {
				r = tls.read(ssl, buf, HIBR_IOCH);
				if (r <= 0) {
					if (tls_again(ssl, r))
						break;
					goto done;
				}
				n = r;
				if (hibr_wrall(plain, buf, (size_t)n) != n)
					goto done;
				if (tls.pending && tls.pending(ssl) > 0)
					continue;
				if (tls.haspending && tls.haspending(ssl))
					continue;
				break;
			}
		}
	}
done:
	free(buf);
	tls.shutdown(ssl);
	_exit(0);
}

/* Who a client's certificate says it is, its subject as RFC 2253 writes one ("CN=distributor,O=itdlabs"), onto o: what could be taken for a separator or would end a line is escaped, so one name cannot be made to read as another. */
void tls_who(void *ssl, str *o)
{
	void *x = tls.peercert(ssl), *b = tls.bio_new(tls.bio_mem());
	char *p = 0;
	long n;

	if (x && b && tls.name_print(b, tls.subject(x), 0, TLS_RFC2253) >= 0 &&
	    (n = tls.bio_ctrl(b, TLS_BIO_INFO, 0, &p)) > 0 && p)
		s_add(o, p, (size_t)n);
	if (b)
		tls.bio_free(b);
}

/* The server end of a relay: accept the handshake within HIBR_TLSHS seconds, then pump. With ca a client must hold a certificate that leads to it, and who that is goes to the handler's end first, a line of its own (net_tlspeer); nothing does when the handshake fails. */
void tls_srelay(int plain, int sock, const char *cert, const char *key,
		const char *ca)
{
	struct timeval tv;
	const char *why = 0;
	void *ctx, *ssl;
	int one = 1;

	relay_detach(plain, sock);
	ctx = tls_certctx(1, cert, key, &why);
	if (!ctx) {
		lg(HIBR_LERR, "tls server: %s", why);
		_exit(1);
	}
	if (ca && tls.ctx_loadv(ctx, ca, 0) != 1) {
		lg(HIBR_LERR, "tls server: %s: cannot be read as certificates", ca);
		_exit(1);
	}
	/* What is written goes at once: on a connection used again the next
	   record would wait up to 40 ms for the last one's acknowledgement. */
	setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
	ssl = tls.new(ctx);
	if (ca)
		tls.set_verify(ssl, TLS_VERIFY_MUST, 0);
	tls.set_fd(ssl, sock);
	tv.tv_sec = HIBR_TLSHS;
	tv.tv_usec = 0;
	setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
	setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
	if (tls.accept(ssl) != 1) {
		why = tls.err_str && tls.err_get ? tls.err_str(tls.err_get()) : 0;
		lg(ca ? HIBR_LINF : HIBR_LDBG, "tls server handshake failed: %s",
		   why && *why ? why : "handshake error");
		_exit(1);
	}
	if (ca) {
		str who;

		s_init(&who);
		tls_who(ssl, &who);
		s_ch(&who, '\n');
		hibr_wrall(plain, who.p, who.n);
		s_free(&who);
	}
	tv.tv_sec = 0;
	setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
	setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
	tls_pump(plain, sock, ssl);
}

/* Pump plaintext between a socket pair and a TLS connection. */
void tls_relay(int plain, int sock, const char *host)
{
	const char *ca = net_cafile(), *key, *own = net_owncert(&key), *bad = 0;
	void *ctx, *ssl;

	relay_detach(plain, sock);
	/* One that cannot be used ends it here, said: sent without it, the
	   server's refusal would be the only thing to go by. */
	if (own) {
		ctx = tls_loadcert() == HIBR_OK ? tls_certctx(0, own, key, &bad) : 0;
		if (!ctx) {
			lg(HIBR_LERR, "HIBR_TLS_CERT: %s", bad ? bad :
			   "libssl lacks what a client's certificate needs");
			_exit(1);
		}
	} else {
		ctx = tls.ctx_new(tls.meth());
	}
	if (!ctx)
		_exit(1);
	tls.ctx_paths(ctx);
	/* After the system's own paths, never instead of them: this adds a
	   location to the same store, so a private CA costs nothing of the
	   public ones. SSL_CERT_FILE, which OpenSSL reads inside the call
	   above, *replaces* the default CA file instead -- which on a box
	   whose public roots live only in that file stops every public
	   certificate verifying. That difference is the whole reason this
	   variable exists rather than a line of documentation. */
	if (ca) {
		if (!tls.ctx_loadv)
			lg(HIBR_LERR, "libssl has no SSL_CTX_load_verify_locations, so HIBR_TLS_CAFILE is not honoured");
		else if (tls.ctx_loadv(ctx, ca, 0) != 1)
			lg(HIBR_LERR, "HIBR_TLS_CAFILE: %s: cannot be read as certificates", ca);
	}
	ssl = tls.new(ctx);
	tls.set_fd(ssl, sock);
	tls.ctrl(ssl, TLS_CTRL_HOST, TLS_NAME_HOST, (void *)host);
	if (!net_insecure()) {
		tls.set_verify(ssl, TLS_VERIFY_PEER, 0);
		tls.set1_host(ssl, host);
	}
	if (tls.connect(ssl) != 1) {
		/* OpenSSL answers a code it does not recognise, and an empty
		   error queue, with a null string -- which printed as
		   "failed: (null)", the least useful thing a diagnostic can
		   say. Found by a test whose handshake fails on purpose. */
		const char *why = 0;

		if (tls.err_str && tls.err_get)
			why = tls.err_str(tls.err_get());
		lg(HIBR_LERR, "tls handshake with %s failed: %s", host,
		   why && *why ? why : "handshake error");
		_exit(1);
	}
	if (!net_insecure() &&
	    tls.verify_result(ssl) != TLS_X509_OK) {
		lg(HIBR_LERR, "tls certificate for %s not trusted", host);
		_exit(1);
	}
	tls_pump(plain, sock, ssl);
}

/* Give the shell a plain descriptor backed by a TLS relay process. */
int net_tls(const char *host, const char *port)
{
	const char *why;
	int sock, fd;

	if (tls_load() != HIBR_OK)
		return -1;
	sock = net_dial(host, port, 0);
	if (sock < 0)
		return -1;
	fd = hibr_tlswrap(sock, host, -1, 0, &why);
	if (fd < 0)
		lg(HIBR_LERR, "%s", why);
	else
		lg(HIBR_LDBG, "tls relay for %s started", host);
	return fd;
}
#endif

/* What the last hibr_tlswrap that failed said. */
str net_tlswhy;

/* Wrap a connected socket in TLS through a relay process -- the one copy
   of what the shell's own /dev/tls, Mail and fetch each wrote out (Gitea
   #356): the plain descriptor to use in its place, or -1 with *why saying
   what failed, the socket closed either way. With pid the relay is this
   process's child, its pid there for the caller to collect when it drops
   the connection; without, it is forked twice and belongs to init, since
   nothing in the shell knows when a descriptor it handed a script has gone.
   noverify 1 skips the certificate check, 0 insists on it whatever
   HIBR_TLS_INSECURE says, and -1 leaves that to the variable. */
int hibr_tlswrap(int sock, const char *host, int noverify, pid_t *pid,
		 const char **why)
{
#ifdef HIBR_TLS
	int sp[2];
	pid_t p;

	s_free(&net_tlswhy);
	if (tls_load() != HIBR_OK) {
		s_cat(&net_tlswhy, "TLS is not available: libssl could not be loaded");
		goto fail;
	}
	if (socketpair(AF_UNIX, SOCK_STREAM, 0, sp) < 0) {
		s_fmt(&net_tlswhy, "socketpair: %s", strerror(errno));
		goto fail;
	}
	fflush(0);
	p = fork();
	if (p < 0) {
		s_fmt(&net_tlswhy, "fork: %s", strerror(errno));
		close(sp[0]);
		close(sp[1]);
		goto fail;
	}
	if (p == 0) {
		close(sp[0]);
		if (!pid) {
			p = fork();
			if (p < 0)
				_exit(1);
			if (p)
				_exit(0);
		}
		fcntl(sock, F_SETFL, fcntl(sock, F_GETFL) & ~O_NONBLOCK);
		if (noverify > 0)
			setenv("HIBR_TLS_INSECURE", "1", 1);
		else if (!noverify)
			unsetenv("HIBR_TLS_INSECURE");
		tls_relay(sp[1], sock, host);
		_exit(0);
	}
	close(sp[1]);
	close(sock);
	if (pid)
		*pid = p;
	else
		while (waitpid(p, 0, 0) < 0 && errno == EINTR)
			;
	return fd_high(sp[0]);
fail:
	close(sock);
	*why = net_tlswhy.p;
	return -1;
#else
	(void)host;
	(void)noverify;
	(void)pid;
	close(sock);
	*why = "this hibr was built without TLS";
	return -1;
#endif
}

/* Serve TLS on an accepted socket through a relay that belongs to init: the plain descriptor to use in its place, or -1 with *why set, the socket closed either way. With ca only a client whose certificate leads to it is served, and what the descriptor gives first is net_tlspeer's to read. */
int net_tlsserve(int sock, const char *cert, const char *key, const char *ca,
		 const char **why)
{
#ifdef HIBR_TLS
	int sp[2];
	pid_t p;

	if (tls_loadsrv() != HIBR_OK) {
		*why = "TLS serving is not available: libssl could not be loaded";
		close(sock);
		return -1;
	}
	if (socketpair(AF_UNIX, SOCK_STREAM, 0, sp) < 0) {
		*why = "socketpair failed";
		close(sock);
		return -1;
	}
	fflush(0);
	p = fork();
	if (p < 0) {
		*why = "fork failed";
		close(sp[0]);
		close(sp[1]);
		close(sock);
		return -1;
	}
	if (p == 0) {
		close(sp[0]);
		p = fork();
		if (p < 0)
			_exit(1);
		if (p)
			_exit(0);
		fcntl(sock, F_SETFL, fcntl(sock, F_GETFL) & ~O_NONBLOCK);
		tls_srelay(sp[1], sock, cert, key, ca);
		_exit(0);
	}
	close(sp[1]);
	close(sock);
	while (waitpid(p, 0, 0) < 0 && errno == EINTR)
		;
	return fd_high(sp[0]);
#else
	(void)cert;
	(void)key;
	(void)ca;
	close(sock);
	*why = "this hibr was built without TLS";
	return -1;
#endif
}

/* Serve TLS to any client, as a module may (hibr.h). */
int hibr_tlsserve(int sock, const char *cert, const char *key, const char **why)
{
	return net_tlsserve(sock, cert, key, 0, why);
}

/* Wait for a relay that checks its client's certificate to say who that is, onto who, for as long as the handshake may take: 1, or 0 when it was refused. A byte at a time, since what follows the line is the client's. */
int net_tlspeer(int fd, str *who)
{
	ssize_t n;
	char c;

	while ((n = read(fd, &c, 1)) == 1 || (n < 0 && errno == EINTR)) {
		if (n < 0)
			continue;
		if (c == '\n')
			return 1;
		s_ch(who, c);
	}
	return 0;
}

/* Check once, before serving, that a certificate and key load and match, and that the authority clients must come from can be read. */
int net_srvcheck(const char *cert, const char *key, const char *ca)
{
#ifdef HIBR_TLS
	const char *why = 0;
	void *ctx;

	if (tls_loadsrv() != HIBR_OK)
		return HIBR_FAIL;
	if (ca && tls_loadpeer() != HIBR_OK)
		return HIBR_FAIL;
	ctx = tls_certctx(1, cert, key, &why);
	if (!ctx) {
		lg(HIBR_LERR, "listen: %s (%s, %s)", why, cert, key);
		return HIBR_FAIL;
	}
	if (ca && tls.ctx_loadv(ctx, ca, 0) != 1) {
		lg(HIBR_LERR, "listen: %s: cannot be read as certificates", ca);
		tls.ctx_free(ctx);
		return HIBR_FAIL;
	}
	tls.ctx_free(ctx);
	return HIBR_OK;
#else
	(void)cert;
	(void)key;
	(void)ca;
	lg(HIBR_LERR, "listen: this hibr was built without TLS");
	return HIBR_FAIL;
#endif
}

struct scheme { char *nm; hibr_open_fn fn; unsigned f; };

/* Find a registered scheme by the /dev/<name>/ prefix of a path. */
struct scheme *sc_find(sh *s, const char *p, const char **rest)
{
	size_t i, n;
	struct scheme *c;

	if (strncmp(p, "/dev/", 5))
		return 0;
	for (i = 0; i < s->schemes.n; i++) {
		c = (struct scheme *)s->schemes.p[i];
		n = strlen(c->nm);
		if (!strncmp(p + 5, c->nm, n) && p[5 + n] == '/') {
			if (rest)
				*rest = p + 6 + n;
			return c;
		}
	}
	return 0;
}

/* Register a /dev/<name>/ handler with its flags, replacing one of the same name. */
int hibr_schemef(sh *s, const char *nm, hibr_open_fn fn, unsigned f)
{
	struct scheme *c;
	size_t i;

	if (!nm || !*nm || strchr(nm, '/') || !fn)
		return HIBR_FAIL;
	for (i = 0; i < s->schemes.n; i++) {
		c = (struct scheme *)s->schemes.p[i];
		if (!strcmp(c->nm, nm)) {
			c->fn = fn;
			c->f = f;
			lg(HIBR_LDBG, "scheme %s replaced", nm);
			return HIBR_OK;
		}
	}
	c = xm(sizeof *c);
	c->nm = xs(nm);
	c->fn = fn;
	c->f = f;
	v_add(&s->schemes, c);
	lg(HIBR_LDBG, "scheme /dev/%s/ registered, flags %u", nm, f);
	return HIBR_OK;
}

/* Register a /dev/<name>/ handler that claims nothing about itself. */
int hibr_scheme(sh *s, const char *nm, hibr_open_fn fn)
{
	return hibr_schemef(s, nm, fn, 0);
}

/* Remove a registered scheme. */
int hibr_unscheme(sh *s, const char *nm)
{
	size_t i;
	struct scheme *c;

	for (i = 0; i < s->schemes.n; i++) {
		c = (struct scheme *)s->schemes.p[i];
		if (strcmp(c->nm, nm))
			continue;
		free(c->nm);
		free(c);
		s->schemes.p[i] = s->schemes.p[s->schemes.n - 1];
		s->schemes.n--;
		return HIBR_OK;
	}
	return HIBR_FAIL;
}

/* Release the scheme table. */
void sc_fini(sh *s)
{
	struct scheme *c;

	while (s->schemes.n) {
		c = (struct scheme *)s->schemes.p[--s->schemes.n];
		free(c->nm);
		free(c);
	}
	v_free(&s->schemes);
}

/* Public name for opening a client connection. */
int hibr_dial(const char *host, const char *port, int udp)
{
	return net_dial(host, port, udp);
}

/* True if this path's scheme says it reads something already on this machine.
   This is a security boundary rather than tidiness: `source` runs what it
   reads, so it honours a scheme only where the module has said opening one
   connects to nothing -- the default is no, and the http module, which
   fetches by being opened, leaves it no (ADR 0043). A later tidy-up will
   want to "generalise" this to every scheme, or to net_is; that is the thing
   not to do. */
int net_sch(sh *s, const char *p)
{
	struct scheme *c = sc_find(s, p, 0);

	return c && (c->f & HIBR_SCH_LOCAL);
}

/* The name of the scheme serving a path, or 0 if no module registered one. */
const char *net_schnm(sh *s, const char *p)
{
	struct scheme *c = sc_find(s, p, 0);

	return c ? c->nm : 0;
}

/* True if a redirection target names a socket rather than a file. */
int net_is(sh *s, const char *p)
{
	return !strncmp(p, "/dev/tcp/", 9) || !strncmp(p, "/dev/udp/", 9) ||
	       !strncmp(p, "/dev/tls/", 9) || !strncmp(p, "/dev/unix/", 10) ||
	       sc_find(s, p, 0) != 0;
}

/* Open a socket named by a virtual path. */
int net_open(sh *s, const char *p)
{
	str host, port;
	int fd = -1;
	const char *rest;
	struct scheme *c = sc_find(s, p, &rest);

	if (c) {
		fd = c->fn(s, rest);
		lg(HIBR_LTRC, "scheme %s opened fd %d", c->nm, fd);
		return fd < 0 ? -1 : fd_high(fd);
	}
	if (!strncmp(p, "/dev/unix/", 10))
		return net_unix(p + 9);
	if (net_split(p + 9, &host, &port) != HIBR_OK) {
		lg(HIBR_LERR, "%s: expected /dev/<proto>/host/port", p);
		return -1;
	}
	if (!strncmp(p, "/dev/tls/", 9)) {
#ifdef HIBR_TLS
		fd = net_tls(host.p, port.p);
#else
		lg(HIBR_LERR, "this build has no TLS support");
#endif
	} else {
		fd = net_dial(host.p, port.p, p[5] == 'u');
	}
	s_free(&host);
	s_free(&port);
	return fd;
}

/* Record a descriptor in a named variable and in the result slot. */
void net_slot(sh *s, const char *nm, int fd)
{
	str b;

	s_init(&b);
	s_num(&b, (long)fd);
	hibr_set(s, nm, b.p, 0);
	hibr_set(s, "RET", b.p, 0);
	s_free(&b);
}

/* Open a client connection and report its descriptor. */
int b_connect(sh *s, int ac, char **av)
{
	int i = 1, udp = 0, tls = 0, unx = 0, fd;
	const char *nm = "FD";

	if (s->sopt & O_PLAN) {
		str c;

		s_init(&c);
		for (i = 1; i < ac; i++) {
			if (i > 1)
				s_ch(&c, ' ');
			s_cat(&c, av[i]);
		}
		pl_note(s, "would connect: connect %s", c.p ? c.p : "");
		s_free(&c);
		return HIBR_FAIL;
	}
	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "-u"))
			udp = 1;
		else if (!strcmp(av[i], "-s"))
			tls = 1;
		else if (!strcmp(av[i], "-U"))
			unx = 1;
		else {
			lg(HIBR_LERR, "connect: %s: unknown option", av[i]);
			return 2;
		}
	}
	if (unx) {
		if (ac - i < 1) {
			lg(HIBR_LERR, "usage: connect -U path [var]");
			return 2;
		}
		fd = net_unix(av[i]);
		if (fd < 0)
			return HIBR_FAIL;
		net_slot(s, ac - i > 1 ? av[i + 1] : nm, net_noinherit(fd));
		return HIBR_OK;
	}
	if (ac - i < 2) {
		lg(HIBR_LERR, "usage: connect [-u|-s] host port [var] | connect -U path [var]");
		return 2;
	}
	if (ac - i > 2)
		nm = av[i + 2];
	if (tls) {
#ifdef HIBR_TLS
		fd = net_tls(av[i], av[i + 1]);
#else
		lg(HIBR_LERR, "this build has no TLS support");
		return HIBR_FAIL;
#endif
	} else {
		fd = net_dial(av[i], av[i + 1], udp);
	}
	if (fd < 0)
		return HIBR_FAIL;
	net_slot(s, nm, net_noinherit(fd));
	return HIBR_OK;
}

/* Describe the peer on the other end of a connection. */
char *net_peer(struct sockaddr *sa, socklen_t n)
{
	str b;
	char *h = xm(NI_MAXHOST), *p = xm(NI_MAXSERV);

	s_init(&b);
	if (getnameinfo(sa, n, h, NI_MAXHOST, p, NI_MAXSERV,
			NI_NUMERICHOST | NI_NUMERICSERV) == 0) {
		s_cat(&b, h);
		s_ch(&b, ':');
		s_cat(&b, p);
	} else {
		s_cat(&b, "unknown");
	}
	free(h);
	free(p);
	return b.p;
}

/* Wait for one connection on a listening descriptor. */
int b_accept(sh *s, int ac, char **av)
{
	struct sockaddr_storage ss;
	socklen_t sl = sizeof ss;
	const char *nm;
	char *peer, *e;
	int fd, lfd, i = 1, ms = -1;
	double t;
	struct pollfd pf;

	if (ac > 2 && !strcmp(av[1], "-t")) {
		t = strtod(av[2], &e);
		if (e == av[2] || *e) {
			lg(HIBR_LERR, "accept: %s: not a number of seconds",
			   av[2]);
			return 2;
		}
		ms = t < 0 ? 0 : t > 2000000 ? 2000000000 : (int)(t * 1000);
		i = 3;
	}
	if (ac <= i) {
		lg(HIBR_LERR, "usage: accept [-t secs] listenfd [var]");
		return 2;
	}
	if (net_fdarg(av[i], &lfd) != HIBR_OK)
		return 2;
	nm = ac > i + 1 ? av[i + 1] : "FD";
	if (ms >= 0) {
		pf.fd = lfd;
		pf.events = POLLIN;
		pf.revents = 0;
		if (poll(&pf, 1, ms) <= 0)
			return HIBR_FAIL;
	}
	fd = accept(lfd, (struct sockaddr *)&ss, &sl);
	if (fd < 0) {
		lg(HIBR_LERR, "accept: %s", strerror(errno));
		return HIBR_FAIL;
	}
	peer = net_who(fd, (struct sockaddr *)&ss, sl);
	hibr_set(s, "REMOTE", peer, 0);
	free(peer);
	net_slot(s, nm, net_noinherit(fd_high(fd)));
	return HIBR_OK;
}

/* Record one end of a coprocess under a readable key and a bash one. */
void cp_slot(sh *s, const char *nm, const char *key, int idx, int fd)
{
	char *ks[1];
	str b;

	s_init(&b);
	s_num(&b, (long)fd);
	ks[0] = (char *)key;
	hibr_setp(s, nm, ks, 1, b.p);
	b.n = 0;
	s_num(&b, (long)idx);
	{
		char *n2 = xs(b.p);
		b.n = 0;
		s_num(&b, (long)fd);
		ks[0] = n2;
		hibr_setp(s, nm, ks, 1, b.p);
		free(n2);
	}
	s_free(&b);
}

/* Start a command as a coprocess, reachable by the same verbs as a socket. */
int b_coproc(sh *s, int ac, char **av)
{
	int in[2], out[2], i = 1, bgjc, k;
	char *path;
	const char *nm = "COPROC";
	pid_t pid;
	str cmd, pv, tx;
	job *jb;

	if (ac < 2) {
		lg(HIBR_LERR, "usage: coproc [name] command [args...]");
		return 2;
	}
	if (ac > 2 && isname(av[1]) && !fn_find(s, av[1]) &&
	    !bi_find(av[1]) && !m_find(s, av[1])) {
		k = nm_kind(s, av[2], 0, &path);
		free(path);
		if (k != NK_NONE && k != NK_KEYWORD) {
			nm = av[1];
			i = 2;
		}
	}
	if (pipe(in) < 0) {
		lg(HIBR_LERR, "coproc: pipe: %s", strerror(errno));
		return HIBR_FAIL;
	}
	if (pipe(out) < 0) {
		lg(HIBR_LERR, "coproc: pipe: %s", strerror(errno));
		close(in[0]);
		close(in[1]);
		return HIBR_FAIL;
	}
	s_init(&cmd);
	for (; i < ac; i++) {
		if (cmd.n)
			s_ch(&cmd, ' ');
		s_sq(&cmd, av[i]);
	}
	if (s->jobs.n)
		jc_tidy(s);
	s_init(&tx);
	s_cat(&tx, "coproc");
	for (k = 1; k < ac; k++) {
		s_ch(&tx, ' ');
		s_cat(&tx, av[k]);
	}
	jb = jc_new(s, tx.p, 1);
	s_free(&tx);
	fflush(0);
	pid = fork();
	if (pid < 0) {
		lg(HIBR_LERR, "coproc: fork: %s", strerror(errno));
		jc_drop(s, jb);
		close(in[0]);
		close(in[1]);
		close(out[0]);
		close(out[1]);
		s_free(&cmd);
		return HIBR_FAIL;
	}
	if (pid == 0) {
		if (s->it && s->tty)
			setpgid(0, 0);
		close(in[1]);
		close(out[0]);
		dup2(in[0], 0);
		dup2(out[1], 1);
		close(in[0]);
		close(out[1]);
		bgjc = s->it && s->tty;
		if (bgjc)
			tr_child(s, 1);
		s->it = 0;
		tr_fork(s);
		tr_nojobs(s);
		if (!bgjc)
			tr_bgign(s);
		hibr_run(s, cmd.p ? cmd.p : "");
		tr_exit(s);
		fflush(0);
		_exit(s->st);
	}
	if (jb->grp)
		setpgid(pid, pid);
	jc_pid(s, jb, (long)pid);
	close(in[0]);
	close(out[1]);
	s_free(&cmd);
	cp_slot(s, nm, "in", 0, fd_high(out[0]));
	cp_slot(s, nm, "out", 1, fd_high(in[1]));
	s_init(&pv);
	s_cat(&pv, nm);
	s_cat(&pv, "_PID");
	{
		str n2;
		s_init(&n2);
		s_num(&n2, (long)pid);
		hibr_set(s, pv.p, n2.p, 0);
		hibr_set(s, "!", n2.p, 0);
		s_free(&n2);
	}
	s_free(&pv);
	lg(HIBR_LINF, "coprocess %s is pid %ld", nm, (long)pid);
	return HIBR_OK;
}

/* Wait until the listening socket has a connection: 0, or -1 when a signal
   came first. poll is never restarted, where accept is under SA_RESTART,
   which is how SIGCHLD is installed -- so a CHLD trap ran during read and
   never during listen (Gitea #675). */
int net_lwait(int lfd)
{
	struct pollfd p;

	p.fd = lfd;
	p.events = POLLIN;
	p.revents = 0;
	return poll(&p, 1, -1) < 0 ? -1 : 0;
}

/* Hear from the relay whether a client was let in, and put who it is in REMOTE_CERT for the handler. */
int net_lwho(sh *s, int fd)
{
	str who;
	int ok;

	s_init(&who);
	ok = net_tlspeer(fd, &who);
	if (ok)
		hibr_set(s, "REMOTE_CERT", who.p ? who.p : "", 0);
	s_free(&who);
	return ok;
}

/* Serve connections, running a handler with the socket as stdin and stdout. */
int b_listen(sh *s, int ac, char **av)
{
	struct sockaddr_storage ss;
	socklen_t sl;
	int i = 1, forky = 0, udp = 0, lim = 0, bnd = 0, lfd, cfd, served = 0;
	int o0, o1;
	char *peer, *cert = 0, *key = 0, *ca = 0;
	const char *why;
	str cmd;
	pid_t pid;

	if (s->sopt & O_PLAN) {
		pl_note(s, "would listen for connections: listen%s%s",
			ac > 1 ? " " : "", ac > 1 ? av[1] : "");
		return HIBR_FAIL;
	}

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "-b"))
			bnd = 1;
		else if (!strcmp(av[i], "-f"))
			forky = 1;
		else if (!strcmp(av[i], "-u"))
			udp = 1;
		else if (!strcmp(av[i], "-n") && i + 1 < ac)
			lim = atoi(av[++i]);
		else if (!strcmp(av[i], "-s") && i + 2 < ac) {
			cert = av[++i];
			key = av[++i];
		} else if (!strcmp(av[i], "-A") && i + 1 < ac) {
			ca = av[++i];
		} else {
			lg(HIBR_LERR, "listen: %s: unknown option", av[i]);
			return 2;
		}
	}
	if (bnd && (forky || lim || cert || ca)) {
		lg(HIBR_LERR, "listen: -b only binds, so -f, -n, -s and -A mean nothing");
		return 2;
	}
	if (ca && !cert) {
		lg(HIBR_LERR, "listen: -A checks a TLS client's certificate, so it wants -s");
		return 2;
	}
	if (cert && udp) {
		lg(HIBR_LERR, "listen: -s serves TLS over a stream, not -u");
		return 2;
	}
	if (ac - i < (bnd ? 1 : 2)) {
		lg(HIBR_LERR, bnd ? "usage: listen -b port [var]"
				  : "usage: listen [-f] [-n count] [-s cert key [-A ca]] port handler");
		return 2;
	}
	if (cert && net_srvcheck(cert, key, ca) != HIBR_OK)
		return HIBR_FAIL;
	lfd = strchr(av[i], '/') ? net_bindunix(av[i]) : net_bind(av[i], udp);
	if (lfd < 0)
		return HIBR_FAIL;
	if (bnd) {
		lg(HIBR_LINF, "bound port %s as fd %d, not serving", av[i],
		   lfd);
		net_slot(s, ac - i > 1 ? av[i + 1] : "FD", lfd);
		return HIBR_OK;
	}
	lg(HIBR_LINF, "serving port %s with %s", av[i], av[i + 1]);
	fcntl(lfd, F_SETFL, fcntl(lfd, F_GETFL) | O_NONBLOCK);
	for (;;) {
		if (tr_pending()) {
			tr_run(s);
			if (s->quit)
				break;
		}
		if (net_lwait(lfd) < 0) {
			if (tr_pending())
				tr_run(s);
			if (s->quit)
				break;
			continue;
		}
		sl = sizeof ss;
		cfd = accept(lfd, (struct sockaddr *)&ss, &sl);
		if (cfd < 0) {
			if (errno == EINTR && tr_pending())
				tr_run(s);
			if (s->quit)
				break;
			if (errno == EINTR || errno == ECONNABORTED ||
			    errno == EPROTO || errno == EAGAIN ||
			    errno == EWOULDBLOCK)
				continue;
			lg(HIBR_LERR, "listen: accept: %s", strerror(errno));
			close(lfd);
			return HIBR_FAIL;
		}
		fcntl(cfd, F_SETFL, fcntl(cfd, F_GETFL) & ~O_NONBLOCK);
		peer = net_who(cfd, (struct sockaddr *)&ss, sl);
		if (cert) {
			cfd = net_tlsserve(cfd, cert, key, ca, &why);
			if (cfd < 0) {
				lg(HIBR_LERR, "listen: %s", why);
				free(peer);
				continue;
			}
		}
		if (ca && !forky && !net_lwho(s, cfd)) {
			close(cfd);
			free(peer);
			continue;
		}
		hibr_set(s, "REMOTE", peer, 0);
		s_init(&cmd);
		s_cat(&cmd, av[i + 1]);
		s_ch(&cmd, ' ');
		s_sq(&cmd, peer);
		free(peer);
		if (forky) {
			fflush(0);
			pid = fork();
			if (pid < 0) {
				lg(HIBR_LERR, "listen: fork: %s",
				   strerror(errno));
				close(cfd);
				s_free(&cmd);
				continue;
			}
			if (pid == 0) {
				pid = fork();
				if (pid < 0) {
					lg(HIBR_LERR, "listen: fork: %s",
					   strerror(errno));
					_exit(1);
				}
				if (pid)
					_exit(0);
				close(lfd);
				/* Asked here, in the connection's own
				   child: one that is slow to say who it
				   is holds up nobody else. */
				if (ca && !net_lwho(s, cfd))
					_exit(1);
				dup2(cfd, 0);
				dup2(cfd, 1);
				close(cfd);
				signal(SIGINT, SIG_DFL);
				s->it = 0;
				tr_fork(s);
				hibr_run(s, cmd.p);
				tr_exit(s);
				fflush(0);
				_exit(s->st);
			}
			close(cfd);
			/* The connection's own child belongs to init too, for
			   the same reason and one more: this used to reap with
			   waitpid(-1), which collects whatever has died --
			   including a child a module started, whose status its
			   own module then could not read. One WNOHANG per
			   connection also left the last child a zombie until
			   the next one arrived, and a burst left the rest. */
			while (waitpid(pid, 0, 0) < 0 && errno == EINTR)
				;
		} else {
			fflush(0);
			o0 = dup(0);
			o1 = dup(1);
			dup2(cfd, 0);
			dup2(cfd, 1);
			hibr_run(s, cmd.p);
			fflush(0);
			dup2(o0, 0);
			dup2(o1, 1);
			close(o0);
			close(o1);
			close(cfd);
		}
		s_free(&cmd);
		served++;
		if (s->quit || (lim && served >= lim))
			break;
	}
	close(lfd);
	lg(HIBR_LDBG, "served %d connection(s)", served);
	return s->quit ? s->st : HIBR_OK;
}

/* Read a descriptor argument: digits and nothing else, or a refusal that names it. */
int net_fdarg(const char *t, int *fd)
{
	const char *p = t;

	while (*p >= '0' && *p <= '9')
		p++;
	if (!*t || *p || p - t > 9) {
		lg(HIBR_LERR, "%s: not a descriptor", t);
		return HIBR_FAIL;
	}
	*fd = atoi(t);
	return HIBR_OK;
}

/* Write arguments to a descriptor. */
/* What each descriptor written with `send -p` still has to take, kept here so a script never cuts a write in a character's middle. */
static vec net_pq;

typedef struct {
	int fd;
	str q;
} net_pend;

/* The queue for fd, made when mk and there is none. */
net_pend *net_pqof(int fd, int mk)
{
	size_t i;
	net_pend *p;

	for (i = 0; i < net_pq.n; i++)
		if (((net_pend *)net_pq.p[i])->fd == fd)
			return net_pq.p[i];
	if (!mk)
		return 0;
	p = xm(sizeof *p);
	memset(p, 0, sizeof *p);
	p->fd = fd;
	s_init(&p->q);
	v_add(&net_pq, p);
	return p;
}

/* Forget fd's queue, taken out by identity. */
void net_pqdrop(int fd)
{
	size_t i;
	net_pend *p;

	for (i = 0; i < net_pq.n; i++) {
		p = net_pq.p[i];
		if (p->fd != fd)
			continue;
		s_free(&p->q);
		free(p);
		net_pq.p[i] = net_pq.p[net_pq.n - 1];
		net_pq.n--;
		return;
	}
}

/* Write what fd takes now of buf, never waiting and never raising SIGPIPE, on every platform: the count written, 0 when it takes nothing now, -1 on an error. As hibr_wrall, a SIGPIPE this write raised is drained and one already pending is left. */
ssize_t net_trywr(int fd, const char *buf, size_t n)
{
	ssize_t k;
	int fl, e, wasp, got;
	sigset_t one, old, pend;

	fl = fcntl(fd, F_GETFL);
	if (fl < 0)
		return -1;
	sigemptyset(&one);
	sigaddset(&one, SIGPIPE);
	if (sigprocmask(SIG_BLOCK, &one, &old) != 0)
		return -1;
	sigemptyset(&pend);
	sigpending(&pend);
	wasp = sigismember(&pend, SIGPIPE) == 1;
	if (!(fl & O_NONBLOCK))
		fcntl(fd, F_SETFL, fl | O_NONBLOCK);
	while ((k = write(fd, buf, n)) < 0 && errno == EINTR)
		;
	e = errno;
	if (!(fl & O_NONBLOCK))
		fcntl(fd, F_SETFL, fl);
	if (!wasp) {
		sigemptyset(&pend);
		sigpending(&pend);
		if (sigismember(&pend, SIGPIPE) == 1)
			sigwait(&one, &got);
	}
	sigprocmask(SIG_SETMASK, &old, NULL);
	errno = e;
	if (k < 0 && (e == EAGAIN || e == EWOULDBLOCK))
		return 0;
	return k;
}

/* send -p: add text to fd's queue and write what it takes now; RET is what is still queued, status 3 while any is, 1 when the peer has gone. */
int net_sendp(sh *s, int fd, str *b)
{
	net_pend *p = net_pqof(fd, 1);
	ssize_t k = 0;
	str t;

	s_add(&p->q, b->p ? b->p : "", b->n);
	while (p->q.n > 0 && (k = net_trywr(fd, p->q.p, p->q.n)) > 0) {
		memmove(p->q.p, p->q.p + k, p->q.n - (size_t)k);
		p->q.n -= (size_t)k;
		p->q.p[p->q.n] = 0;
	}
	if (k < 0) {
		lg(HIBR_LDBG, "send -p: %d: %s; its queue forgotten", fd, strerror(errno));
		net_pqdrop(fd);
		hibr_set(s, "RET", "0", 0);
		return HIBR_FAIL;
	}
	k = (ssize_t)p->q.n;
	if (!k)
		net_pqdrop(fd);
	s_init(&t);
	s_fmt(&t, "%ld", (long)k);
	hibr_set(s, "RET", t.p, 0);
	s_free(&t);
	return k ? 3 : HIBR_OK;
}

int b_send(sh *s, int ac, char **av)
{
	int i = 1, nl = 1, fd, pend = 0, clr = 0, r;
	str b;

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "-n"))
			nl = 0;
		else if (!strcmp(av[i], "-r"))
			nl = 2;
		else if (!strcmp(av[i], "-p"))
			pend = 1;
		else if (!strcmp(av[i], "-c"))
			clr = 1;
		else {
			lg(HIBR_LERR, "send: %s: unknown option", av[i]);
			return 2;
		}
	}
	if (ac - i < 1) {
		lg(HIBR_LERR, "usage: send [-n|-r] [-p] fd text... | send -c fd");
		return 2;
	}
	if (net_fdarg(av[i], &fd) != HIBR_OK)
		return 2;
	i++;
	if (clr) {
		net_pqdrop(fd);
		return HIBR_OK;
	}
	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "-n"))
			nl = 0;
		else if (!strcmp(av[i], "-r"))
			nl = 2;
		else
			break;
	}
	fflush(0);
	s_init(&b);
	for (; i < ac; i++) {
		if (b.n)
			s_ch(&b, ' ');
		s_cat(&b, av[i]);
	}
	if (pend && !b.n) {
		r = net_sendp(s, fd, &b);
		s_free(&b);
		return r;
	}
	if (nl == 2)
		s_cat(&b, "\r\n");
	else if (nl)
		s_ch(&b, '\n');
	if (pend) {
		r = net_sendp(s, fd, &b);
		s_free(&b);
		return r;
	}
	/* hibr_wrall, not write: a peer that has gone must come back as
	   EPIPE for this builtin to report, never as a signal that ends the
	   script -- which is what `send` is for, and is why wm/ctl.hibr
	   answers a request this way rather than with a redirection
	   (Gitea #229). A redirection stays lethal, deliberately. */
	if (hibr_wrall(fd, b.p ? b.p : "", b.n) != (ssize_t)b.n) {
		lg(HIBR_LERR, "send: %s", strerror(errno));
		s_free(&b);
		return HIBR_FAIL;
	}
	s_free(&b);
	return HIBR_OK;
}

/* Whether a descriptor is a datagram socket, where every read takes a whole datagram. */
int net_isdgram(int fd)
{
	int ty = 0;
	socklen_t l = sizeof ty;

	return getsockopt(fd, SOL_SOCKET, SO_TYPE, &ty, &l) == 0 &&
	       ty == SOCK_DGRAM;
}

/* Read from a descriptor into a variable. */
/* What is waiting on fd now, never waited for: at most HIBR_PENDMAX bytes; HIBR_FAIL at end of file or on an error. */
int net_pending(int fd, str *b)
{
	struct pollfd p;
	int r, avail = 0;
	ssize_t n;
	char *buf;

	p.fd = fd;
	p.events = POLLIN;
	p.revents = 0;
	while ((r = poll(&p, 1, 0)) < 0 && errno == EINTR)
		;
	if (r < 0)
		return HIBR_FAIL;
	if (r == 0) {
		lg(HIBR_LDBG, "recv -p: nothing waiting on %d", fd);
		return HIBR_OK;
	}
	if (ioctl(fd, FIONREAD, &avail) < 0)
		avail = HIBR_IOCH;
	if (avail <= 0) {
		lg(HIBR_LDBG, "recv -p: %d is readable with nothing to read: its end", fd);
		return HIBR_FAIL;
	}
	if (avail > HIBR_PENDMAX)
		avail = HIBR_PENDMAX;
	buf = xm((size_t)avail);
	while ((n = read(fd, buf, (size_t)avail)) < 0 && errno == EINTR)
		;
	if (n <= 0) {
		free(buf);
		return HIBR_FAIL;
	}
	s_add(b, buf, (size_t)n);
	free(buf);
	lg(HIBR_LDBG, "recv -p: took %ld bytes waiting on %d", (long)n, fd);
	return HIBR_OK;
}

int b_recv(sh *s, int ac, char **av)
{
	int i = 1, fd, all = 0, want = 0, hasn = 0, pend = 0;
	const char *nm, *q;
	str b;
	char *buf;
	ssize_t n;
	char c;

	for (; i < ac && av[i][0] == '-' && av[i][1]; i++) {
		if (!strcmp(av[i], "-a"))
			all = 1;
		else if (!strcmp(av[i], "-p"))
			pend = 1;
		else if (!strcmp(av[i], "-n") && i + 1 < ac) {
			q = av[++i];
			while (*q >= '0' && *q <= '9')
				q++;
			if (!*av[i] || *q || q - av[i] > 9) {
				lg(HIBR_LERR, "recv: %s: invalid number",
				   av[i]);
				return 2;
			}
			want = atoi(av[i]);
			hasn = 1;
		} else {
			lg(HIBR_LERR, "recv: %s: unknown option", av[i]);
			return 2;
		}
	}
	if (ac - i < 1) {
		lg(HIBR_LERR, "usage: recv [-a|-p|-n bytes] fd [var]");
		return 2;
	}
	if (net_fdarg(av[i], &fd) != HIBR_OK)
		return 2;
	i++;
	fflush(0);
	nm = i < ac ? av[i] : "REPLY";
	s_init(&b);
	if (hasn && !want) {
		lg(HIBR_LDBG, "recv -n 0 reads nothing");
	} else if (pend) {
		if (net_pending(fd, &b) != HIBR_OK) {
			s_free(&b);
			return HIBR_FAIL;
		}
	} else if (net_isdgram(fd)) {
		buf = xm(65536);
		n = recv(fd, buf, 65536, 0);
		if (n < 0) {
			free(buf);
			s_free(&b);
			return HIBR_FAIL;
		}
		if (want && n > want)
			n = want;
		if (!all && !want) {
			while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r'))
				n--;
		}
		s_add(&b, buf, (size_t)n);
		free(buf);
		lg(HIBR_LDBG, "recv took one datagram, %ld bytes", (long)n);
	} else if (all || want) {
		buf = xm(HIBR_IOCH);
		while ((n = read(fd, buf, want && want - (int)b.n < HIBR_IOCH ?
					     (size_t)(want - (int)b.n) :
					     HIBR_IOCH)) > 0) {
			s_add(&b, buf, (size_t)n);
			if (want && (int)b.n >= want)
				break;
		}
		free(buf);
	} else {
		while ((n = read(fd, &c, 1)) == 1 && c != '\n')
			if (c != '\r')
				s_ch(&b, c);
		if (n <= 0 && !b.n) {
			s_free(&b);
			return HIBR_FAIL;
		}
	}
	hibr_set(s, nm, b.p ? b.p : "", 0);
	hibr_set(s, "RET", b.p ? b.p : "", 0);
	s_free(&b);
	return HIBR_OK;
}
