#ifndef HIBR_WB_H
#define HIBR_WB_H

#include "hibr.h"
#include "../display.h"
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

/* The size of a cell, in the page's own CSS pixels, for a page drawn as
   cells: the viewport is a window's columns times WB_CW wide and its rows
   times WB_CH tall, and a screenshot taken at 1/WB_CW is exactly one pixel a
   column and two a row, one for each half of a half-block cell. A page
   drawn as pixels is laid out at the terminal's own cell size instead
   (wb_cellsz), so it is never stretched (Gitea #342). */
#ifndef WB_CW
#define WB_CW 8
#define WB_CH 16
#endif

/* How long a reply may take before a call gives up, in milliseconds. */
#ifndef WB_WAITMS
#define WB_WAITMS 8000
#endif
/* How long after a browser stopped answering before another is started. */
#ifndef WB_RESTMS
#define WB_RESTMS 30000
#endif

enum { JV_NULL, JV_BOOL, JV_NUM, JV_STR, JV_ARR, JV_OBJ };

typedef struct jv jv;
struct jv {
	int t;
	double n;
	str s;
	vec k, v;
};

/* The second cell of a character two columns wide: drawn by the first. */
#ifndef WB_CONT
#define WB_CONT 0xFFFFFFFEu
#endif

/* One cell of a rendered page. */
typedef struct wb_cell wb_cell;
struct wb_cell {
	unsigned cp, fg, bg, attr;
	int link;
};

/* A tab: a page target in the browser, attached on a session of its own. */
/* How long a page may go on loading before the log says so. */
#ifndef WB_SLOWMS
#define WB_SLOWMS 20000
#endif

typedef struct wb_tab wb_tab;
struct wb_tab {
	int id, rows, cols, loading, dirty, focus;
	/* When this tab began loading what it is loading, and whether the
	   log has been told it is taking too long (Gitea #327). */
	long navat;
	int navwarn;
	char *target, *session;
	str url, title;
	wb_cell *grid;
	int grows, gcols;
	vec links;
	long sx, sy;
	/* The page as pixels, for a terminal that can paint them: a
	   screenshot at the viewport's own size, kept from one render to the
	   next. A page drawn this way is the page -- real fonts, pictures,
	   layout -- and has no text layer at all, because a text cell paints
	   its own background and would box out the bitmap behind every glyph
	   (ADR 0037). pixels is set by `web mode ID pixels`. */
	int pixels;
	/* The CSS pixels a cell stands for, as the viewport was last set:
	   WB_CW by WB_CH as cells, the terminal's own cell as pixels. */
	int cw, ch;
	unsigned char *shot;
	int shotw, shoth;
	/* Set by `web set` and `web mode`: the page's zoom in percent (0 is
	   100), whether a zoom style is on the page now, whether image
	   requests are refused, and text only -- a render that reads nothing,
	   since the caller draws the page's text itself. */
	int zoom, zoomed, noimg, textonly;
	/* Gitea #285: the languages the pages are asked for (null for the
	   browser's own) and whether the user agent override has carried
	   one, so clearing it is sent too; the user agent `web set ua` gave;
	   whether the network domain is on, which the extra headers and the
	   blocked addresses both need; and the scripts added to every new
	   document for Do Not Track and for notifications, kept by the
	   identifiers the browser gave them so they can be taken off. */
	char *lang, *uaset, *dntjs, *notejs;
	int langsent, netup;
	/* Gitea #289, #292: how tall the page is and how much of it shows,
	   from the last render, for a scroll bar; and live, a screencast
	   kept running only as the signal that the page has repainted, with
	   repaints a render itself causes kept quiet until hushto. */
	long sh, vh, hushto;
	int live, hush;
	/* Gitea #305: when the tab's sound is recorded (`web sound`: 0 off,
	   1 at the first press, 2 as each page loads), the script that says
	   so to each new document, and sndgo, a page loaded with snd 2 whose
	   recording the next take starts -- not the event, which arrives
	   inside another call's wait. */
	int snd, sndgo;
	char *sndjs;
	/* `web set T render async` (NONBLOCKING step 1, ADR 0049): a render
	   sends and returns, and a later one builds what came back. aid and
	   sid are the page-reading and screenshot requests out, and hid the
	   text being hidden between them, the last sent at
	   asent for a page of arows by acols; ax and as their answers; fresh
	   both are in and not yet built. dirty stays the engine's own word
	   that the page repainted, and `web dirty` answers it or fresh. */
	int async, aid, hid, sid, arows, acols, fresh;
	/* The page's text was last told to hide, and which way of drawing the
	   render out was begun for: either can be another by the time its
	   answers come (`web mode`). */
	int veil, apix;
	long asent;
	jv *ax, *as;
	/* `web evask`: the ids of scripts asked and not yet read. */
	vec asks;
	/* The navigation out and the address it went to: Page.navigate is
	   answered when the page has committed or failed, which is as long as
	   the network takes -- a name server timing out, a server that never
	   answers -- so it is sent and taken when it comes (wb_navdone),
	   never waited for as if the browser had stopped answering. */
	int nid;
	char *navurl;
};

/* The browser: one Chromium for the whole shell, driven over a pipe. */
typedef struct wb_br wb_br;
struct wb_br {
	pid_t pid;
	int in, out, next;
	str buf;
	vec tabs;
	vec events;
	char *profile;
	int tmpprofile;
	char *ua;
	/* `web config`: what the next start runs, over the environment. */
	char *cfbin, *cfprof, *cfargs;
	/* Downloads (Gitea #285): where they go, each one begun as its guid
	   and name in turn, and each one ended as a line for `web
	   downloaded`; and a page's notifications as lines for `web notes`.
	   Browser-wide, since that is what the protocol offers. */
	char *dldir;
	vec dlbegun, dlended, notes;
	/* A browser that stops answering is stopped: stuck counts calls in a
	   row that got no answer (two, or one at the browser's own level, end
	   it), and failat is when it was stopped or failed to start, so no
	   other is started for WB_RESTMS -- every call meanwhile fails at
	   once, where each used to wait WB_WAITMS and a hung browser held the
	   desktop's every frame for seconds (owner, 2026-10-20). hung is
	   set while one is stopped for that: its tabs are forgotten without
	   asking it to close them, since each ask would wait, find no
	   answer and stop it again, for ever. */
	int stuck, hung;
	long failat;
};

extern wb_br wb;

jv *jv_parse(const char *p, size_t n);
void jv_free(jv *v);
jv *jv_get(jv *o, const char *k);
jv *jv_path(jv *o, const char *path);
const char *jv_str(jv *v);
double jv_num(jv *v);
void jv_quote(str *o, const char *p);
void jv_write(str *o, jv *v);

int wb_start(void);
void wb_stop(void);
extern vec wb_gone;
void wb_bury(void);
void wb_useragent(void);
int wb_alive(void);
void wb_err(int lv, const char *f, ...);
jv *wb_call(const char *method, const char *params, const char *session);
int wb_req(const char *method, const char *params, const char *session);
int wb_send(const char *method, const char *params, const char *session);
int wb_dropped(int id);
void wb_drop(int id);
jv *wb_reply(int id);
jv *wb_result(const char *method, jv *v);
void wb_noanswer(const char *method, const char *session);
void wb_aclear(wb_tab *t);
void wb_askclear(wb_tab *t);
int wb_aprog(wb_tab *t);
int wb_pump(int ms);
int wb_events(void);

wb_tab *wb_tabget(const char *id);
wb_tab *wb_tabopen(const char *url);
void wb_tabclose(wb_tab *t);
int wb_go(wb_tab *t, const char *url);
int wb_navdone(int id, jv *m);
int wb_loading(wb_tab *t);
extern const dp_api *wb_dp;
int wb_size(wb_tab *t, int rows, int cols);
void wb_cellsz(wb_tab *t, int *cw, int *ch);
void wb_slow(wb_tab *t);
long wb_ms(void);
int wb_render(wb_tab *t);
int wb_eval(wb_tab *t, const char *js, str *out);
int wb_evalg(wb_tab *t, const char *js, str *out, int gesture);
int wb_evalsend(wb_tab *t, const char *js);
int wb_evvalue(jv *r, str *out);
int wb_evask(wb_tab *t, const char *js);
int wb_evget(wb_tab *t, int id, str *out);
char *wb_extractjs(wb_tab *t);
jv *wb_extracted(jv *r);
void wb_build(wb_tab *t, jv *v, int now, jv *shot);
int wb_arender(wb_tab *t);
void wb_shotreq(wb_tab *t, str *b);
void wb_shotput(wb_tab *t, jv *r);
void wb_hidetext(wb_tab *t, int on);
const char *wb_hidejs(int on);
int wb_veilreq(wb_tab *t, int on);
void wb_unveil(wb_tab *t);
void wb_ashoot(wb_tab *t);
void wb_pixels(wb_tab *t);
int wb_sndguard(wb_tab *t);
int wb_sound(wb_tab *t, const char *mode);
int wb_docjs(wb_tab *t, char **slot, const char *js);
int wb_click(wb_tab *t, int row, int col);
int wb_wheel(wb_tab *t, int dy);
int wb_key(wb_tab *t, const char *key);
int wb_type(wb_tab *t, const char *text);
int wb_hist(wb_tab *t, int d);
int wb_draw(sh *s, const dp_api *dp, wb_tab *t, const char *pane, int row,
	    int col, int h, int w, int prow, int pcol, int ph, int pw);
void wb_gridfree(wb_tab *t);
int wb_tap(wb_tab *t);
int wb_tapseek(wb_tab *t);
int wb_take(sh *s, wb_tab *t, int vfd, int afd);
int wb_set(wb_tab *t, const char *k, const char *v);
int wb_setua(wb_tab *t, const char *ua);
void wb_imgpaused(wb_tab *t, jv *m);
void wb_zoomapply(wb_tab *t);
int wb_config(const char *k, const char *v);
int wb_clear(int ac, char **av);
int wb_permit(const char *name, const char *how);
int wb_downloads(const char *dir);
void wb_drain(sh *s, vec *q);
void wb_dlevent(const char *meth, jv *m);
void wb_noteevent(jv *m);
int wb_pdf(wb_tab *t, const char *path);

#endif
