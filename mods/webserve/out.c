#include "ws.h"
#include <stdio.h>
#include <string.h>
#include <strings.h>

int ws_sent, ws_head;

/* Text escaped for HTML: what may stand in text and in a quoted attribute. */
void ws_esc(str *o, const char *p)
{
	for (; *p; p++) {
		switch (*p) {
		case '&': s_cat(o, "&amp;"); break;
		case '<': s_cat(o, "&lt;"); break;
		case '>': s_cat(o, "&gt;"); break;
		case '"': s_cat(o, "&quot;"); break;
		case '\'': s_cat(o, "&#39;"); break;
		default: s_ch(o, *p);
		}
	}
	if (!o->p)
		s_cat(o, "");
}

/* The reason phrase for a status. */
const char *ws_why(int status)
{
	switch (status) {
	case 200: return "OK";
	case 201: return "Created";
	case 204: return "No Content";
	case 303: return "See Other";
	case 304: return "Not Modified";
	case 400: return "Bad Request";
	case 401: return "Unauthorized";
	case 403: return "Forbidden";
	case 404: return "Not Found";
	case 405: return "Method Not Allowed";
	case 408: return "Request Timeout";
	case 409: return "Conflict";
	case 410: return "Gone";
	case 413: return "Content Too Large";
	case 422: return "Unprocessable Content";
	case 429: return "Too Many Requests";
	case 431: return "Request Header Fields Too Large";
	case 500: return "Internal Server Error";
	case 501: return "Not Implemented";
	case 503: return "Service Unavailable";
	}
	return status < 300 ? "OK" : status < 400 ? "Redirect" :
	       status < 500 ? "Client Error" : "Server Error";
}

/* Whether a block of header lines holds one of this name, in any case. */
int ws_hashdr(const char *extra, const char *name)
{
	size_t n = strlen(name);
	const char *p = extra;

	while (p && *p) {
		if (!strncasecmp(p, name, n) && p[n] == ':')
			return 1;
		p = strchr(p, '\n');
		if (p)
			p++;
	}
	return 0;
}

/* Write the one response a request gets, to standard output: 0, or -1 when one went already or the write failed. */
int ws_send(int status, const char *type, const char *body, size_t n,
	    const char *extra)
{
	str o;
	int r;

	if (ws_sent) {
		lg(HIBR_LERR, "webserve: a response was already sent for this request");
		return -1;
	}
	ws_sent = 1;
	if (!ws_shut && !ws_ktake())
		ws_shut = 1;
	s_init(&o);
	s_fmt(&o, "HTTP/1.1 %d %s\r\n", status, ws_why(status));
	if (type && *type)
		s_fmt(&o, "Content-Type: %s\r\n", type);
	s_fmt(&o, "Content-Length: %lu\r\n", (unsigned long)n);
	if (!ws_hashdr(extra, "cache-control"))
		s_cat(&o, "Cache-Control: no-store\r\n");
	if (ws_shut)
		s_cat(&o, "Connection: close\r\n");
	else
		s_fmt(&o, "Connection: keep-alive\r\nKeep-Alive: timeout=%ld\r\n", ws_lim[WS_LKEEP]);
	s_cat(&o, "X-Content-Type-Options: nosniff\r\n"
		  "X-Frame-Options: DENY\r\n"
		  "Referrer-Policy: same-origin\r\n"
		  "Content-Security-Policy: frame-ancestors 'none'\r\n");
	if (extra)
		s_cat(&o, extra);
	s_cat(&o, "\r\n");
	if (n && !ws_head)
		s_add(&o, body, n);
	fflush(stdout);
	r = hibr_wrall(ws_out, o.p, o.n) < 0 ? -1 : 0;
	if (r)
		ws_shut = 1;
	s_free(&o);
	return r;
}
