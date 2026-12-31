#include "ws.h"
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <unistd.h>

/* Connections kept for more than one request (`webserve limit keep`): the
   child `listen -f` forked for one goes round, and what its functions opened
   -- a database -- is there for the next request. See Kept connections in
   mods/webserve/README.md for what is cleared between two. */

int ws_in = 0, ws_out = 1, ws_shut = 1;
static int kp_life[2] = { -1, -1 }, kp_slots = -1, kp_got;
static pid_t kp_pid;

/* A copy of fd out of a script's way, closed in every program started. */
int ws_khigh(int fd)
{
	int n = fcntl(fd, F_DUPFD_CLOEXEC, 64);

	close(fd);
	return n;
}

/* Made once, by the process that serves: a pipe whose end tells its children that it has gone, and a file of no name whose bytes, locked, are the places for kept connections -- a killed child's lock goes with it. */
int ws_ksetup(void)
{
	int p[2], fd;
	FILE *f;

	if (kp_pid)
		return HIBR_OK;
	if (pipe(p) < 0) {
		lg(HIBR_LERR, "webserve limit keep: %s", strerror(errno));
		return HIBR_FAIL;
	}
	kp_life[0] = ws_khigh(p[0]);
	kp_life[1] = ws_khigh(p[1]);
	f = tmpfile();
	fd = f ? dup(fileno(f)) : -1;
	if (f)
		fclose(f);
	kp_slots = fd < 0 ? -1 : ws_khigh(fd);
	if (kp_life[0] < 0 || kp_life[1] < 0 || kp_slots < 0) {
		lg(HIBR_LERR, "webserve limit keep: %s", strerror(errno));
		ws_kend();
		return HIBR_FAIL;
	}
	kp_pid = getpid();
	return HIBR_OK;
}

/* Let go of what ws_ksetup made. */
void ws_kend(void)
{
	int i;

	for (i = 0; i < 2; i++) {
		if (kp_life[i] >= 0)
			close(kp_life[i]);
		kp_life[i] = -1;
	}
	if (kp_slots >= 0)
		close(kp_slots);
	kp_slots = -1;
	kp_pid = 0;
	kp_got = 0;
}

/* Whether the server this child was forked by has gone: a kept connection would go on answering from what it was. */
int ws_kgone(void)
{
	struct pollfd p;

	p.fd = kp_life[0];
	p.events = POLLIN;
	p.revents = 0;
	return poll(&p, 1, 0) > 0;
}

/* Begin to serve a connection that may be kept: 1 when it may. Only a child of the process that asked for it keeps any, since one served without `listen -f` would hold every other client up. The connection leaves descriptors 0 and 1 for ones of its own, so that nothing a function runs reads the next request or writes into the next answer: what is printed goes to standard error, and there is nothing to read. */
int ws_kbegin(void)
{
	int one = 1, nul;

	if (ws_lim[WS_LKEEP] < 1 || !kp_pid || getpid() == kp_pid || ws_in)
		return 0;
	nul = open("/dev/null", O_RDONLY | O_CLOEXEC);
	if (nul < 0)
		return 0;
	fflush(stdout);
	ws_in = fcntl(0, F_DUPFD_CLOEXEC, 64);
	ws_out = fcntl(1, F_DUPFD_CLOEXEC, 64);
	if (ws_in < 0 || ws_out < 0) {
		if (ws_in >= 0)
			close(ws_in);
		if (ws_out >= 0)
			close(ws_out);
		ws_in = 0;
		ws_out = 1;
		close(nul);
		return 0;
	}
	dup2(nul, 0);
	close(nul);
	dup2(2, 1);
	if (kp_life[1] >= 0)
		close(kp_life[1]);
	kp_life[1] = -1;
	/* The second answer on a connection would wait for the first one's
	   acknowledgement, up to 40 ms; no matter if it is no TCP socket. */
	setsockopt(ws_out, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
	return 1;
}

/* The connection is done with: standard input and output are it again, for whatever the handler does after. */
void ws_kdone(void)
{
	fflush(stdout);
	dup2(ws_in, 0);
	dup2(ws_out, 1);
	close(ws_in);
	close(ws_out);
	ws_in = 0;
	ws_out = 1;
	ws_shut = 1;
}

/* Whether this connection may stay open after the answer now being written: it has one of the places there are, taken once and held till it ends, and the server is still there. */
int ws_ktake(void)
{
	struct flock l;
	long i;

	if (ws_kgone())
		return 0;
	for (i = 0; !kp_got && i < ws_lim[WS_LKEPT]; i++) {
		memset(&l, 0, sizeof l);
		l.l_type = F_WRLCK;
		l.l_whence = SEEK_SET;
		l.l_start = (off_t)i;
		l.l_len = 1;
		if (fcntl(kp_slots, F_SETLK, &l) == 0)
			kp_got = 1;
	}
	if (!kp_got)
		lg(HIBR_LDBG, "webserve: %ld connections are kept already, this one closes", ws_lim[WS_LKEPT]);
	return kp_got;
}

/* Wait for the next request on a kept connection: 1 when it begins, 0 when nothing came in time or the server has gone. */
int ws_kwait(void)
{
	long end = ws_ms() + ws_lim[WS_LKEEP] * 1000, left;
	struct pollfd p[2];

	for (;;) {
		left = end - ws_ms();
		if (left <= 0)
			return 0;
		p[0].fd = ws_in;
		p[1].fd = kp_life[0];
		p[0].events = p[1].events = POLLIN;
		p[0].revents = p[1].revents = 0;
		if (poll(p, 2, left > 3600000 ? 3600000 : (int)left) < 0) {
			if (errno == EINTR)
				continue;
			return 0;
		}
		if (p[1].revents)
			return 0;
		if (p[0].revents)
			return 1;
	}
}

/* Whether a request leaves its connection fit for another: HTTP/1.1, no `Connection: close`, and not a byte more than itself -- a client that sends on without waiting is answered once and has to come again. */
int ws_kreq(ws_req *q)
{
	size_t i, n;
	const char *p;

	if (!q->minor || q->left)
		return 0;
	for (i = 0; i < q->hn.n; i++) {
		if (strcmp(q->hn.p[i], "connection"))
			continue;
		for (p = q->hv.p[i]; *p; p += n) {
			p += strspn(p, ", \t");
			n = strcspn(p, ", \t");
			if (n == 5 && !strncasecmp(p, "close", 5))
				return 0;
		}
	}
	return 1;
}
