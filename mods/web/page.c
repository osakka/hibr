#define _GNU_SOURCE

#include "../b64.h"
#include "wb.h"
#include "../img/im.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* What a page is asked for each frame: every visible character with where
   it sits, its colour and weight and link; the form fields with what is in
   them; the links; where it is scrolled to. The page is laid out at
   the tab's own cell size in CSS pixels (wb_cellsz), so a character's cell
   is its position divided by those. */
static const char wb_extract[] =
	"(function(CW,CH){"
	"const W=innerWidth,H=innerHeight;"
	"const o={t:[],l:[],f:[],u:location.href,ti:document.title,sx:scrollX,sy:scrollY,"
	"sh:Math.max((document.documentElement||{}).scrollHeight||0,(document.body||{}).scrollHeight||0),vh:H};"
	"function col(c){const m=/rgba?\\(([\\d.]+),\\s*([\\d.]+),\\s*([\\d.]+)(?:,\\s*([\\d.]+))?/.exec(c||'');"
	"if(!m)return -1;if(m[4]!==undefined&&+m[4]<0.1)return -1;"
	"return ((+m[1]|0)<<16)|((+m[2]|0)<<8)|(+m[3]|0);}"
	"const lk=new Map();"
	"function li(el){const a=el.closest('a[href]');if(!a)return -1;let i=lk.get(a);"
	"if(i===undefined){i=o.l.length;lk.set(a,i);o.l.push([a.href,(a.innerText||'').trim().slice(0,200)]);}return i;}"
	"const root=document.body||document.documentElement;if(!root)return JSON.stringify(o);"
	"const w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);"
	"const r=document.createRange();let n;"
	"while(n=w.nextNode()){"
	"const s=n.textContent;if(!s.trim())continue;"
	"const el=n.parentElement;if(!el)continue;"
	"r.selectNodeContents(n);const bb=r.getBoundingClientRect();"
	"if(bb.bottom<0||bb.top>H||bb.right<0||bb.left>W||(bb.width==0&&bb.height==0))continue;"
	"const cs=getComputedStyle(el);"
	"if(cs.visibility!='visible'||+cs.opacity<0.05)continue;"
	"const fg=col(cs.color);"
	"const at=(+cs.fontWeight>=600?1:0)|(cs.fontStyle=='italic'?2:0)|"
	"((cs.textDecorationLine||'').indexOf('underline')>=0?4:0)|((cs.textDecorationLine||'').indexOf('line-through')>=0?8:0);"
	"const L=li(el);let run=null;let i=0;"
	"while(i<s.length){const cp=s.codePointAt(i);const k=cp>0xffff?2:1;"
	"r.setStart(n,i);r.setEnd(n,i+k);const q=r.getBoundingClientRect();i+=k;"
	"if(q.width==0||cp==10||cp==13||cp==9){continue;}"
	"const cx=Math.floor(q.left/CW+0.3),cy=Math.floor((q.top+q.height/2)/CH);"
	"if(cy<0||cy*CH>=H||cx<0||cx*CW>=W){run=null;continue;}"
	"const ch=String.fromCodePoint(cp);"
	"if(run&&run[1]==cy){run[2]+=ch;run[6]++;continue;}"
	"run=[cx,cy,ch,fg,at,L,1];o.t.push(run);}"
	"}"
	"for(const e of document.querySelectorAll('input,textarea,select')){"
	"const q=e.getBoundingClientRect();if(q.bottom<0||q.top>H||q.width==0||q.height==0)continue;"
	"const ty=(e.type||'').toLowerCase();if(ty=='hidden')continue;let v='',ph=0;"
	"if(e.tagName=='SELECT')v=((e.options[e.selectedIndex]||{}).text||'');"
	"else if(ty=='checkbox')v=e.checked?'[x]':'[ ]';"
	"else if(ty=='radio')v=e.checked?'(*)':'( )';"
	"else if(ty=='password')v='*'.repeat(e.value.length);"
	"else v=e.value||'';"
	"if(!v&&e.placeholder){v=e.placeholder;ph=1;}"
	"const cx=Math.floor(q.left/CW+0.3),cy=Math.floor((q.top+Math.min(q.height,CH)/2)/CH);"
	"o.f.push([cx,cy,Math.max(1,Math.round(q.width/CW)),v.replace(/\\n/g,' ').slice(0,1000),ph,"
	"document.activeElement===e?1:0,(ty=='checkbox'||ty=='radio'||ty=='submit'||ty=='button'||ty=='reset')?1:0]);}"
	"return JSON.stringify(o);})(%d,%d)";

/* The tab a handle names, or null with the reason said. */
wb_tab *wb_tabget(const char *id)
{
	size_t i;
	wb_tab *t;
	long n = strtol(id ? id : "", 0, 10);

	for (i = 0; i < wb.tabs.n; i++) {
		t = wb.tabs.p[i];
		if (t && t->id == n)
			return t;
	}
	wb_err(HIBR_LERR, "web: no tab %s", id ? id : "");
	return 0;
}

/* Free a tab's frame. */
void wb_gridfree(wb_tab *t)
{
	size_t i;

	free(t->grid);
	t->grid = 0;
	t->grows = t->gcols = 0;
	for (i = 0; i < t->links.n; i++)
		free(t->links.p[i]);
	v_free(&t->links);
}

/* Open a tab, at a page or a blank one; null with the reason said. */
wb_tab *wb_tabopen(const char *url)
{
	wb_tab *t;
	jv *r;
	str p;
	static int next = 1;

	if (wb_start() != HIBR_OK)
		return 0;
	r = wb_call("Target.createTarget", "{\"url\":\"about:blank\"}", 0);
	if (!r)
		return 0;
	t = xm(sizeof *t);
	memset(t, 0, sizeof *t);
	s_init(&t->url);
	s_init(&t->title);
	t->target = xs(jv_str(jv_path(r, "result.targetId")));
	jv_free(r);
	s_init(&p);
	s_cat(&p, "{\"targetId\":");
	jv_quote(&p, t->target);
	s_cat(&p, ",\"flatten\":true}");
	r = wb_call("Target.attachToTarget", p.p, 0);
	s_free(&p);
	if (!r) {
		free(t->target);
		free(t);
		return 0;
	}
	t->session = xs(jv_str(jv_path(r, "result.sessionId")));
	jv_free(r);
	t->id = next++;
	v_add(&wb.tabs, t);
	r = wb_call("Page.enable", "{}", t->session);
	jv_free(r);
	if (wb.ua) {
		s_init(&p);
		s_cat(&p, "{\"userAgent\":");
		jv_quote(&p, wb.ua);
		s_cat(&p, "}");
		r = wb_call("Emulation.setUserAgentOverride", p.p, t->session);
		s_free(&p);
		jv_free(r);
	}
	wb_size(t, 24, 80);
	wb_sndguard(t);
	if (url && *url)
		wb_go(t, url);
	return t;
}

/* Close a tab, and its page in the browser. */
void wb_tabclose(wb_tab *t)
{
	size_t i;
	str p;
	jv *r;

	if (wb_alive() && t->target && !wb.hung) {
		s_init(&p);
		s_cat(&p, "{\"targetId\":");
		jv_quote(&p, t->target);
		s_cat(&p, "}");
		r = wb_call("Target.closeTarget", p.p, 0);
		jv_free(r);
		s_free(&p);
	}
	for (i = 0; i < wb.tabs.n && wb.tabs.p[i] != t; i++)
		;
	/* The browser did not answer that either, and was stopped with every
	   tab, this one too. */
	if (i == wb.tabs.n)
		return;
	wb.tabs.p[i] = 0;
	wb_aclear(t);
	wb_askclear(t);
	wb_gridfree(t);
	wb_drop(t->nid);
	free(t->navurl);
	free(t->shot);
	free(t->target);
	free(t->session);
	free(t->lang);
	free(t->uaset);
	free(t->dntjs);
	free(t->sndjs);
	free(t->notejs);
	s_free(&t->url);
	s_free(&t->title);
	memset(t, 0, sizeof *t);
	v_add(&wb_gone, t);
}

/* Tabs closed and empty, and not freed yet: a browser that stops answering
   is stopped and its tabs closed from inside whatever was asked of one, up
   to the command that asked, each of which still has the tab in hand. */
vec wb_gone;

/* Free them: at the start of a command, when nobody has. */
void wb_bury(void)
{
	while (wb_gone.n)
		free(wb_gone.p[--wb_gone.n]);
	v_free(&wb_gone);
}

/* Go to an address: asked, and answered when it comes (wb_navdone). A
   navigation still out is replaced, and its answer is nobody's. */
int wb_go(wb_tab *t, const char *url)
{
	str p;

	s_init(&p);
	s_cat(&p, "{\"url\":");
	jv_quote(&p, url);
	s_cat(&p, "}");
	wb_drop(t->nid);
	t->nid = wb_req("Page.navigate", p.p, t->session);
	s_free(&p);
	if (!t->nid)
		return HIBR_FAIL;
	free(t->navurl);
	t->navurl = xs(url);
	t->loading = 1;
	t->dirty = 1;
	return HIBR_OK;
}

/* Whether a tab is loading: its navigation not answered yet, or its page
   not loaded since. A load event of the page before can arrive while the
   navigation is out, and is not this page's. */
int wb_loading(wb_tab *t)
{
	return t->loading || t->nid;
}

/* A navigation's answer, taken as it arrives: the page committed, and
   loads from here, as it did when this was waited for; one that failed is
   said with the browser's reason, and one the browser refused outright
   leaves the tab not loading. Whether id was a tab's navigation; m is
   taken. */
int wb_navdone(int id, jv *m)
{
	size_t i;
	wb_tab *t = 0;
	jv *r;
	const char *err;

	for (i = 0; i < wb.tabs.n && !t; i++)
		if (wb.tabs.p[i] && ((wb_tab *)wb.tabs.p[i])->nid == id)
			t = wb.tabs.p[i];
	if (!t)
		return 0;
	t->nid = 0;
	wb.stuck = 0;
	r = wb_result("Page.navigate", m);
	if (!r) {
		t->loading = 0;
		return 1;
	}
	err = jv_str(jv_path(r, "result.errorText"));
	if (*err) {
		/* An aborted navigation is a download, or one replaced by the
		   next: not a page that failed, and said only at debug. */
		wb_err(strcmp(err, "net::ERR_ABORTED") ? HIBR_LWRN : HIBR_LDBG,
		       "web: %s: %s", t->navurl ? t->navurl : "", err);
		t->url.n = 0;
		s_cat(&t->url, t->navurl ? t->navurl : "");
	}
	t->loading = 1;
	t->dirty = 1;
	jv_free(r);
	return 1;
}

/* The CSS pixels a cell of this tab stands for. As cells it is WB_CW by
   WB_CH, the half-block grid's own. As pixels it is what a cell of the
   terminal really measures, one CSS pixel to a screen pixel: the page was
   laid out at 8 by 16 a cell whatever the font, so a larger font meant
   fewer cells, a narrower page laid out larger, and a screenshot the
   display then stretched -- bigger and jagged (Gitea #342). Now the font
   changes nothing about a page, and Zoom is what sizes one. */
void wb_cellsz(wb_tab *t, int *cw, int *ch)
{
	int w = 0, h = 0;

	*cw = WB_CW;
	*ch = WB_CH;
	if (!t->pixels || !wb_dp || !wb_dp->cellpx)
		return;
	wb_dp->cellpx(&w, &h);
	if (w > 1 && h > 1) {
		*cw = w;
		*ch = h;
	}
}

/* Lay a tab's page out at rows by cols cells -- again whenever what a cell
   stands for has changed since, which a font change or a mode change does
   with the same rows and cols. */
int wb_size(wb_tab *t, int rows, int cols)
{
	str b;
	jv *r;
	int cw, ch;

	if (rows < 1 || cols < 1)
		return HIBR_FAIL;
	wb_cellsz(t, &cw, &ch);
	if (rows == t->rows && cols == t->cols && cw == t->cw && ch == t->ch)
		return HIBR_OK;
	s_init(&b);
	s_fmt(&b, "{\"width\":%d,\"height\":%d,\"deviceScaleFactor\":1,"
	      "\"mobile\":false}", cols * cw, rows * ch);
	r = wb_call("Emulation.setDeviceMetricsOverride", b.p, t->session);
	s_free(&b);
	if (!r)
		return HIBR_FAIL;
	jv_free(r);
	lg(HIBR_LDBG, "web: tab laid out at %dx%d cells of %dx%d", cols, rows,
	   cw, ch);
	t->rows = rows;
	t->cols = cols;
	t->cw = cw;
	t->ch = ch;
	t->dirty = 1;
	return HIBR_OK;
}

/* Run JavaScript in a tab's page; its value as text into out -- a string
   as it is, anything else as JSON. */
int wb_eval(wb_tab *t, const char *js, str *out)
{
	return wb_evalg(t, js, out, 0);
}

/* The same, as if the person had just pressed something when gesture is
   set: what the page may then do -- play sound, ask for its own tab --
   follows from it. */
int wb_evalg(wb_tab *t, const char *js, str *out, int gesture)
{
	str p;
	jv *r, *v, *x;

	s_init(&p);
	s_cat(&p, "{\"expression\":");
	jv_quote(&p, js);
	s_cat(&p, ",\"returnByValue\":true,\"awaitPromise\":true");
	if (gesture)
		s_cat(&p, ",\"userGesture\":true");
	s_cat(&p, "}");
	r = wb_call("Runtime.evaluate", p.p, t->session);
	s_free(&p);
	if (!r)
		return HIBR_FAIL;
	return wb_evvalue(r, out);
}

/* A script's reply as its value: a string as it is, anything else as JSON;
   a thrown error said, and HIBR_FAIL. Frees the reply. */
int wb_evvalue(jv *r, str *out)
{
	jv *x, *v;

	x = jv_path(r, "result.exceptionDetails");
	if (x) {
		v = jv_path(x, "exception.description");
		wb_err(HIBR_LERR, "web: %s", v ? jv_str(v) : jv_str(jv_get(x, "text")));
		jv_free(r);
		return HIBR_FAIL;
	}
	v = jv_path(r, "result.result.value");
	if (v && v->t == JV_STR)
		s_cat(out, v->s.p ? v->s.p : "");
	else if (v)
		jv_write(out, v);
	jv_free(r);
	return HIBR_OK;
}

/* Ask a script without waiting (hibr-browser's NONBLOCKING, cap evask): the
   request's id, kept against the tab, or 0. wb_evget reads the answer on a
   later frame. */
int wb_evask(wb_tab *t, const char *js)
{
	str p;
	int id;

	s_init(&p);
	s_cat(&p, "{\"expression\":");
	jv_quote(&p, js);
	s_cat(&p, ",\"returnByValue\":true,\"awaitPromise\":true}");
	id = wb_req("Runtime.evaluate", p.p, t->session);
	s_free(&p);
	if (id)
		v_add(&t->asks, (void *)(intptr_t)id);
	return id;
}

/* An asked script's answer: 1 while it has not come (or the id is not this
   tab's, or was already read), 0 with its value in out, 2 for a script the
   page refused, said in the log. An answer is read once. */
int wb_evget(wb_tab *t, int id, str *out)
{
	size_t i;
	jv *r;

	for (i = 0; i < t->asks.n; i++)
		if ((int)(intptr_t)t->asks.p[i] == id)
			break;
	if (i == t->asks.n)
		return 1;
	wb_events();
	r = wb_reply(id);
	if (!r)
		return 1;
	t->asks.p[i] = t->asks.p[--t->asks.n];
	r = wb_result("Runtime.evaluate", r);
	if (!r)
		return 2;
	return wb_evvalue(r, out) == HIBR_OK ? 0 : 2;
}

/* A colour as the display takes it. */
unsigned wb_rgb(int r, int g, int b)
{
	return DP_RGB | ((unsigned)r << 16) | ((unsigned)g << 8) | (unsigned)b;
}

/* Decode a UTF-8 character; its code point, and how long it was in *n. */
unsigned wb_utf8(const char *s, int *n)
{
	const unsigned char *u = (const unsigned char *)s;

	if (u[0] < 0x80) {
		*n = 1;
		return u[0];
	}
	if ((u[0] & 0xE0) == 0xC0 && u[1]) {
		*n = 2;
		return ((unsigned)(u[0] & 0x1F) << 6) | (u[1] & 0x3F);
	}
	if ((u[0] & 0xF0) == 0xE0 && u[1] && u[2]) {
		*n = 3;
		return ((unsigned)(u[0] & 0x0F) << 12) | ((unsigned)(u[1] & 0x3F) << 6) |
		       (u[2] & 0x3F);
	}
	if ((u[0] & 0xF8) == 0xF0 && u[1] && u[2] && u[3]) {
		*n = 4;
		return ((unsigned)(u[0] & 0x07) << 18) | ((unsigned)(u[1] & 0x3F) << 12) |
		       ((unsigned)(u[2] & 0x3F) << 6) | (u[3] & 0x3F);
	}
	*n = 1;
	return 0xFFFD;
}

/* Run a script and not wait for it: the browser runs a session's messages
   in order, so whatever is sent next sees what it did. */
int wb_evalsend(wb_tab *t, const char *js)
{
	str p;
	int r;

	s_init(&p);
	s_cat(&p, "{\"expression\":");
	jv_quote(&p, js);
	s_cat(&p, ",\"returnByValue\":true}");
	r = wb_send("Runtime.evaluate", p.p, t->session);
	s_free(&p);
	return r;
}

/* The script that makes the page's text invisible, or visible again, so
   the picture behind it has its backgrounds and images and no letters
   drawn into them. */
const char *wb_hidejs(int on)
{
	return on ?
		"(()=>{let s=document.getElementById('__hibr_hide');"
		"if(!s){s=document.createElement('style');s.id='__hibr_hide';"
		"s.textContent='*,*::before,*::after,input,textarea{color:transparent!important;"
		"-webkit-text-fill-color:transparent!important;text-shadow:none!important;"
		"caret-color:transparent!important}';}"
		"const p=document.head||document.documentElement;"
		"if(!p)return 0;p.appendChild(s);return 1})()" :
		"(()=>{const s=document.getElementById('__hibr_hide');"
		"if(s)s.remove();return 1})()";
}

/* The same, waited for: the screenshot asked for next is taken after it. */
void wb_hidetext(wb_tab *t, int on)
{
	str o;

	s_init(&o);
	t->veil = on;
	wb_eval(t, wb_hidejs(on), &o);
	s_free(&o);
}

/* The screenshot request's parameters, at the scroll position the page
   reading found. A page drawn as pixels wants the screenshot at its own
   size; one drawn as cells wants one pixel a column and two a row, which
   is exactly what a half block shows. */
void wb_shotreq(wb_tab *t, str *b)
{
	s_fmt(b, "{\"format\":\"png\",\"clip\":{\"x\":%ld,\"y\":%ld,"
	      "\"width\":%d,\"height\":%d,\"scale\":%.6f}}", t->sx, t->sy,
	      t->cols * t->cw, t->rows * t->ch, t->pixels ? 1.0 : 1.0 / t->cw);
}

/* The pixels behind the page: a screenshot at one pixel a column and two a
   row, each cell a half block of its two. */
void wb_pixels(wb_tab *t)
{
	str b;
	jv *r;

	s_init(&b);
	wb_shotreq(t, &b);
	/* Hidden only for the path that draws the text again. A page drawn
	   as cells is this picture with its letters put back as real cells
	   over it, so they must not be in it twice; a page drawn as pixels
	   *is* the page -- nothing is drawn over it at all -- and hiding
	   its text leaves a picture of backgrounds and images with no words
	   anywhere in it, which is a browser that renders beautifully and
	   says nothing (Gitea #210). */
	wb_hidetext(t, !t->pixels);
	r = wb_call("Page.captureScreenshot", b.p, t->session);
	s_free(&b);
	if (!t->pixels)
		wb_hidetext(t, 0);
	wb_shotput(t, r);
}

/* A screenshot's reply put behind the page: kept whole as pixels, or as
   half blocks in the grid. Frees the reply. */
void wb_shotput(wb_tab *t, jv *r)
{
	str png, err;
	image im;
	int row, col;
	wb_cell *c;
	unsigned char *top, *bot;

	if (!r)
		return;
	s_init(&png);
	s_init(&err);
	memset(&im, 0, sizeof im);
	if (b64_dec(&png, jv_str(jv_path(r, "result.data")),
		    strlen(jv_str(jv_path(r, "result.data"))), 1) >= 0 &&
	    im_pngmem((const unsigned char *)png.p, png.n, &im, &err) == HIBR_OK) {
		if (t->pixels) {
			/* Keep the picture itself; there is no text layer to
			   build, and the cells it covers belong to it. */
			free(t->shot);
			t->shot = im.px;
			t->shotw = im.w;
			t->shoth = im.h;
			im.px = 0;
			s_free(&png);
			s_free(&err);
			jv_free(r);
			return;
		}
		for (row = 0; row < t->rows; row++)
			for (col = 0; col < t->cols; col++) {
				c = t->grid + (size_t)row * t->cols + col;
				if (col >= im.w || row * 2 >= im.h)
					continue;
				top = im.px + ((size_t)(row * 2) * im.w + col) * 3;
				bot = row * 2 + 1 < im.h ? top + (size_t)im.w * 3 : top;
				c->fg = wb_rgb(top[0], top[1], top[2]);
				c->bg = wb_rgb(bot[0], bot[1], bot[2]);
				c->cp = memcmp(top, bot, 3) ? 0x2580 : ' ';
			}
	} else {
		lg(HIBR_LDBG, "web: the page's picture: %s", err.p ? err.p : "?");
	}
	free(im.px);
	s_free(&png);
	s_free(&err);
	jv_free(r);
}

/* The colour a cell's text sits on: the average of its two halves. */
unsigned wb_under(wb_cell *c)
{
	unsigned a = c->fg & 0xFFFFFF, b = c->bg & 0xFFFFFF;

	if (c->cp == ' ')
		return c->bg;
	return wb_rgb((int)((((a >> 16) & 255) + ((b >> 16) & 255)) / 2),
		      (int)((((a >> 8) & 255) + ((b >> 8) & 255)) / 2),
		      (int)(((a & 255) + (b & 255)) / 2));
}

/* A colour far enough from a background to be read on it. */
unsigned wb_legible(unsigned fg, unsigned bg)
{
	int fr = (fg >> 16) & 255, fgg = (fg >> 8) & 255, fb = fg & 255;
	int br = (bg >> 16) & 255, bgg = (bg >> 8) & 255, bb = bg & 255;
	int d = abs(fr - br) + abs(fgg - bgg) + abs(fb - bb);
	int lum = br * 3 + bgg * 6 + bb;

	if (d >= 120)
		return fg;
	return lum > 1280 ? wb_rgb(0, 0, 0) : wb_rgb(255, 255, 255);
}

int ed_width(const char *p);

/* How many columns a character takes: two for a wide one, none for one
   that combines with the last. */
int wb_width(const char *s, int n)
{
	char b[8];

	memcpy(b, s, (size_t)n);
	b[n] = 0;
	return ed_width(b);
}

/* Put text at a cell and on, a character to a cell or two to a wide one,
   in a colour and an attribute, over what is there. */
void wb_puttext(wb_tab *t, int col, int row, const char *s, long fg,
		unsigned attr, int link, int max)
{
	wb_cell *c;
	unsigned cp, bg;
	int n, k = 0, cw;

	if (row < 0 || row >= t->rows)
		return;
	while (*s && col < t->cols && (max < 0 || k < max)) {
		cp = wb_utf8(s, &n);
		cw = wb_width(s, n);
		s += n;
		if (cw == 0)
			continue;
		if (cw == 2 && col + 1 >= t->cols)
			break;
		if (col >= 0) {
			c = t->grid + (size_t)row * t->cols + col;
			bg = wb_under(c);
			c->cp = cp;
			c->bg = bg;
			c->fg = fg < 0 ? wb_legible(wb_rgb(0, 0, 0), bg) :
				wb_legible(wb_rgb((int)((fg >> 16) & 255),
						  (int)((fg >> 8) & 255),
						  (int)(fg & 255)), bg);
			c->attr = attr;
			c->link = link;
			if (cw == 2) {
				c[1] = c[0];
				c[1].cp = WB_CONT;
			}
		}
		col += cw;
		k += cw;
	}
}

/* Draw a tab's page into its frame: the pixels, then the text and the
   form fields over them. */
/* Say once in the log that a page has been loading for too long -- the
   one thing a window showing nothing could not tell anybody (Gitea #327).
   Asked at each render, which a loading tab has every frame. */
void wb_slow(wb_tab *t)
{
	long now = wb_ms();

	if (!wb_loading(t)) {
		t->navat = 0;
		return;
	}
	if (!t->navat) {
		t->navat = now;
		t->navwarn = 0;
		return;
	}
	if (t->navwarn || now - t->navat < WB_SLOWMS)
		return;
	t->navwarn = 1;
	wb_err(HIBR_LWRN, "web: %s is still loading after %ld s",
	   t->url.p ? t->url.p : "a page", (now - t->navat) / 1000);
}

/* The script that reads the page's text, layout and scroll position. */
char *wb_extractjs(wb_tab *t)
{
	char *js = xm(sizeof wb_extract + 32);

	snprintf(js, sizeof wb_extract + 32, wb_extract, t->cw, t->ch);
	return js;
}

/* The page reading's reply as the page's value, or null with the reason
   said. Frees the reply. */
jv *wb_extracted(jv *r)
{
	jv *x, *v;
	str out;

	if (!r)
		return 0;
	x = jv_path(r, "result.exceptionDetails");
	if (x) {
		v = jv_path(x, "exception.description");
		wb_err(HIBR_LERR, "web: %s", v ? jv_str(v) : jv_str(jv_get(x, "text")));
		jv_free(r);
		return 0;
	}
	s_init(&out);
	v = jv_path(r, "result.result.value");
	if (v && v->t == JV_STR)
		s_cat(&out, v->s.p ? v->s.p : "");
	else if (v)
		jv_write(&out, v);
	jv_free(r);
	v = jv_parse(out.p ? out.p : "", out.n);
	s_free(&out);
	return v;
}

int wb_render(wb_tab *t)
{
	char *js;
	str out;
	jv *v;
	int k;

	if (t->rows < 1 || t->cols < 1)
		return HIBR_FAIL;
	wb_slow(t);
	if (t->async && !t->textonly)
		return wb_arender(t);
	/* Cleared before the extraction, never after it: wb_eval waits for
	   its own reply by pumping the pipe, and wb_pump hands every event
	   queued behind it to wb_event -- Page.loadEventFired among them,
	   which sets dirty again. Clearing at the end wiped the one signal
	   saying the page this render read is already out of date, and a
	   Browser window then kept a blank new document for ever (Gitea
	   #182). A failed render puts it back; nothing else would. */
	t->dirty = 0;
	if (t->textonly)
		return HIBR_OK;
	wb_zoomapply(t);
	js = wb_extractjs(t);
	s_init(&out);
	k = wb_eval(t, js, &out);
	free(js);
	if (k != HIBR_OK) {
		s_free(&out);
		t->dirty = 1;
		return HIBR_FAIL;
	}
	v = jv_parse(out.p ? out.p : "", out.n);
	s_free(&out);
	if (!v) {
		t->dirty = 1;
		return HIBR_FAIL;
	}
	wb_build(t, v, 1, 0);
	return HIBR_OK;
}

/* The page from its reading v: the grid, the picture behind it -- taken
   now, or the screenshot reply shot an async render already has -- and
   the text, links and fields over it. Frees v and shot. */
void wb_build(wb_tab *t, jv *v, int now, jv *shot)
{
	jv *a, *e;
	size_t i, n;
	unsigned at;
	int k, *rs, *re;

	t->sx = (long)jv_num(jv_get(v, "sx"));
	t->sy = (long)jv_num(jv_get(v, "sy"));
	t->sh = (long)jv_num(jv_get(v, "sh"));
	t->vh = (long)jv_num(jv_get(v, "vh"));
	t->url.n = 0;
	s_cat(&t->url, jv_str(jv_get(v, "u")));
	t->title.n = 0;
	s_cat(&t->title, jv_str(jv_get(v, "ti")));
	wb_gridfree(t);
	n = (size_t)t->rows * t->cols;
	t->grid = xm(n * sizeof *t->grid);
	for (i = 0; i < n; i++) {
		t->grid[i].cp = ' ';
		t->grid[i].fg = wb_rgb(0, 0, 0);
		t->grid[i].bg = wb_rgb(255, 255, 255);
		t->grid[i].attr = 0;
		t->grid[i].link = -1;
	}
	t->grows = t->rows;
	t->gcols = t->cols;
	if (now)
		wb_pixels(t);
	else
		wb_shotput(t, shot);
	a = jv_get(v, "l");
	for (i = 0; a && i < a->v.n; i++)
		v_add(&t->links, xs(jv_str(jv_path(a->v.p[i], "0"))));
	a = jv_get(v, "t");
	rs = xm(sizeof *rs * (size_t)t->rows);
	re = xm(sizeof *re * (size_t)t->rows);
	for (k = 0; k < t->rows; k++)
		rs[k] = re[k] = -1;
	for (i = 0; a && i < a->v.n; i++) {
		int cx, cy, len;

		e = a->v.p[i];
		k = (int)jv_num(jv_path(e, "4"));
		at = (k & 1 ? DP_BOLD : 0) | (k & 2 ? DP_ITAL : 0) |
		     (k & 4 ? DP_UNDER : 0) | (k & 8 ? DP_STRIKE : 0);
		cx = (int)jv_num(jv_path(e, "0"));
		cy = (int)jv_num(jv_path(e, "1"));
		len = (int)jv_num(jv_path(e, "6"));
		if (cy >= 0 && cy < t->rows) {
			if (rs[cy] >= 0 && cx >= rs[cy] && cx < re[cy])
				cx = re[cy];
			if (rs[cy] < 0 || cx < rs[cy])
				rs[cy] = cx;
			if (cx + len > re[cy])
				re[cy] = cx + len;
		}
		wb_puttext(t, cx, cy, jv_str(jv_path(e, "2")),
			   (long)jv_num(jv_path(e, "3")), at,
			   (int)jv_num(jv_path(e, "5")), -1);
	}
	free(rs);
	free(re);
	a = jv_get(v, "f");
	t->focus = 0;
	for (i = 0; a && i < a->v.n; i++) {
		int cx, cy, w, ph, fo, btn, j;
		const char *val;

		e = a->v.p[i];
		cx = (int)jv_num(jv_path(e, "0"));
		cy = (int)jv_num(jv_path(e, "1"));
		w = (int)jv_num(jv_path(e, "2"));
		val = jv_str(jv_path(e, "3"));
		ph = (int)jv_num(jv_path(e, "4"));
		fo = (int)jv_num(jv_path(e, "5"));
		btn = (int)jv_num(jv_path(e, "6"));
		if (fo)
			t->focus = 1;
		if (!btn)
			for (j = 0; j < w; j++)
				wb_puttext(t, cx + j, cy, " ", 0x000000, DP_UNDER, -1, 1);
		wb_puttext(t, cx, cy, val, ph ? 0x808080 : 0x000000,
			   (btn ? 0 : DP_UNDER) | (fo ? DP_BOLD : 0), -1,
			   btn ? -1 : w);
		if (fo && !btn) {
			int vl = 0, nn;
			const char *q = val;

			while (*q && !ph) {
				wb_utf8(q, &nn);
				q += nn;
				vl++;
			}
			if (vl < w && cx + vl >= 0 && cx + vl < t->cols && cy >= 0 &&
			    cy < t->rows)
				t->grid[(size_t)cy * t->cols + cx + vl].attr |= DP_REV;
		}
	}
	jv_free(v);
}

/* Forget the scripts a tab asked and nobody read: an answer still to
   come is freed as it arrives. */
void wb_askclear(wb_tab *t)
{
	size_t i;

	for (i = 0; i < t->asks.n; i++)
		wb_drop((int)(intptr_t)t->asks.p[i]);
	v_free(&t->asks);
}

/* Forget an async render's requests and answers: a reply still to come is
   freed as it arrives. */
void wb_aclear(wb_tab *t)
{
	wb_drop(t->aid);
	wb_drop(t->hid);
	wb_drop(t->sid);
	t->aid = t->hid = t->sid = t->fresh = 0;
	jv_free(t->ax);
	jv_free(t->as);
	t->ax = t->as = 0;
}

/* Ask for the page's text to be hidden, or shown again, and its answer
   waited for by nothing: the id, or 0. */
int wb_veilreq(wb_tab *t, int on)
{
	str p;
	int id;

	s_init(&p);
	s_cat(&p, "{\"expression\":");
	jv_quote(&p, wb_hidejs(on));
	s_cat(&p, ",\"returnByValue\":true}");
	id = wb_req("Runtime.evaluate", p.p, t->session);
	s_free(&p);
	if (id)
		t->veil = on;
	return id;
}

/* Show a page's text again if it was hidden, whatever way of drawing it has
   come to since. */
void wb_unveil(wb_tab *t)
{
	if (t->veil && wb_evalsend(t, wb_hidejs(0)) == HIBR_OK)
		t->veil = 0;
}

/* Send what an async render asks the page for, in turn: the screenshot
   at the scroll position the reading found, once the text is hidden. The
   page runs a session's messages in order, but the screenshot is the
   browser's copy of a frame already made, so the hide's own reply is
   waited for before it is asked -- as the synchronous render does. */
void wb_ashoot(wb_tab *t)
{
	str b;

	s_init(&b);
	wb_shotreq(t, &b);
	t->sid = wb_req("Page.captureScreenshot", b.p, t->session);
	s_free(&b);
	t->asent = wb_ms();
	t->hushto = t->asent + 200;
}

/* Move an async render on with what has come in: the reading's reply
   hides the text (cells) or asks for the screenshot (pixels, its text shown
   first where an earlier render left it hidden), the hide's
   asks for the screenshot, and the screenshot's makes the pair fresh and
   shows the text again. A request out longer than WB_WAITMS is the
   browser not answering. Whether the tab is fresh. */
int wb_aprog(wb_tab *t)
{
	jv *r;

	/* Begun for the other way of drawing (`web mode` since): its picture
	   would be of another size, or with its text hidden in a page nothing
	   is drawn over -- which then stayed hidden, every picture after
	   without a word in it, since what showed the text again asked how
	   the page is drawn now. */
	if ((t->aid || t->hid || t->sid || t->fresh) && t->apix != t->pixels) {
		wb_unveil(t);
		wb_aclear(t);
		t->dirty = 1;
		return 0;
	}
	if (t->aid && (r = wb_reply(t->aid))) {
		t->aid = 0;
		wb.stuck = 0;
		t->ax = wb_extracted(wb_result("Runtime.evaluate", r));
		if (!t->ax) {
			t->dirty = 1;
			return 0;
		}
		t->sx = (long)jv_num(jv_get(t->ax, "sx"));
		t->sy = (long)jv_num(jv_get(t->ax, "sy"));
		if (t->pixels && !t->veil)
			wb_ashoot(t);
		else {
			t->hid = wb_veilreq(t, !t->pixels);
			t->asent = wb_ms();
			t->hushto = t->asent + 200;
		}
		if (!t->hid && !t->sid) {
			wb_aclear(t);
			t->dirty = 1;
			return 0;
		}
	}
	if (t->hid && (r = wb_reply(t->hid))) {
		t->hid = 0;
		jv_free(r);
		wb_ashoot(t);
		if (!t->sid) {
			wb_unveil(t);
			wb_aclear(t);
			t->dirty = 1;
			return 0;
		}
	}
	if (t->sid && (r = wb_reply(t->sid))) {
		t->sid = 0;
		wb.stuck = 0;
		wb_unveil(t);
		t->as = wb_result("Page.captureScreenshot", r);
		t->fresh = 1;
		t->hushto = wb_ms() + 200;
	}
	if ((t->aid || t->hid || t->sid) && wb_ms() - t->asent > WB_WAITMS) {
		wb_unveil(t);
		wb_noanswer(t->sid ? "Page.captureScreenshot" : "Runtime.evaluate",
			    t->session);
		wb_aclear(t);
		t->dirty = 1;
		return 0;
	}
	return t->fresh;
}

/* An async render: build the last answer if one is in, and ask for the
   next if the page has repainted and nothing is out. Never waits. A page
   read at another size is not built, and the new size's own repaint asks
   again. */
int wb_arender(wb_tab *t)
{
	str p;
	char *js;
	jv *x, *sh;

	wb_events();
	wb_aprog(t);
	if (t->fresh) {
		x = t->ax;
		sh = t->as;
		t->ax = t->as = 0;
		t->fresh = 0;
		if (t->arows == t->rows && t->acols == t->cols)
			wb_build(t, x, 0, sh);
		else {
			jv_free(x);
			jv_free(sh);
			t->dirty = 1;
		}
	}
	if (!t->dirty || t->aid || t->hid || t->sid)
		return HIBR_OK;
	t->dirty = 0;
	wb_zoomapply(t);
	js = wb_extractjs(t);
	s_init(&p);
	s_cat(&p, "{\"expression\":");
	jv_quote(&p, js);
	s_cat(&p, ",\"returnByValue\":true,\"awaitPromise\":true}");
	free(js);
	t->aid = wb_req("Runtime.evaluate", p.p, t->session);
	s_free(&p);
	t->asent = wb_ms();
	t->arows = t->rows;
	t->acols = t->cols;
	t->apix = t->pixels;
	if (!t->aid) {
		t->dirty = 1;
		return HIBR_FAIL;
	}
	return HIBR_OK;
}

/* A click on a cell, as the browser takes one: pressed and let go at the
   middle of the cell. */
int wb_click(wb_tab *t, int row, int col)
{
	str b;
	jv *r;
	int x = col * t->cw + t->cw / 2, y = row * t->ch + t->ch / 2;

	s_init(&b);
	s_fmt(&b, "{\"type\":\"mousePressed\",\"x\":%d,\"y\":%d,"
	      "\"button\":\"left\",\"clickCount\":1}", x, y);
	r = wb_call("Input.dispatchMouseEvent", b.p, t->session);
	jv_free(r);
	b.n = 0;
	s_fmt(&b, "{\"type\":\"mouseReleased\",\"x\":%d,\"y\":%d,"
	      "\"button\":\"left\",\"clickCount\":1}", x, y);
	r = wb_call("Input.dispatchMouseEvent", b.p, t->session);
	jv_free(r);
	s_free(&b);
	t->dirty = 1;
	return HIBR_OK;
}

/* The wheel, dy rows down (up when negative), over the middle of the page. */
int wb_wheel(wb_tab *t, int dy)
{
	str b;
	jv *r;

	s_init(&b);
	s_fmt(&b, "{\"type\":\"mouseWheel\",\"x\":%d,\"y\":%d,"
	      "\"deltaX\":0,\"deltaY\":%d}", t->cols * t->cw / 2,
	      t->rows * t->ch / 2, dy * t->ch);
	r = wb_call("Input.dispatchMouseEvent", b.p, t->session);
	jv_free(r);
	s_free(&b);
	t->dirty = 1;
	return HIBR_OK;
}

/* One key event of a type, with its name, code and number. */
void wb_keyev(wb_tab *t, const char *type, const char *key, const char *code,
	      int vk, const char *text, int mods)
{
	str p;
	jv *r;

	s_init(&p);
	s_cat(&p, "{\"type\":");
	jv_quote(&p, type);
	s_cat(&p, ",\"key\":");
	jv_quote(&p, key);
	s_cat(&p, ",\"code\":");
	jv_quote(&p, code);
	s_cat(&p, ",\"windowsVirtualKeyCode\":");
	s_num(&p, vk);
	s_cat(&p, ",\"nativeVirtualKeyCode\":");
	s_num(&p, vk);
	s_cat(&p, ",\"modifiers\":");
	s_num(&p, mods);
	if (text && *text) {
		s_cat(&p, ",\"text\":");
		jv_quote(&p, text);
		s_cat(&p, ",\"unmodifiedText\":");
		jv_quote(&p, text);
	}
	s_cat(&p, "}");
	r = wb_call("Input.dispatchKeyEvent", p.p, t->session);
	jv_free(r);
	s_free(&p);
}

/* A key by the name the console gives it -- enter, backspace, up, shift-tab,
   a letter -- pressed and let go in the page. */
int wb_key(wb_tab *t, const char *key)
{
	static const struct { const char *nm, *key, *code, *text; int vk; } ks[] = {
		{ "enter", "Enter", "Enter", "\r", 13 },
		{ "backspace", "Backspace", "Backspace", 0, 8 },
		{ "tab", "Tab", "Tab", 0, 9 },
		{ "escape", "Escape", "Escape", 0, 27 },
		{ "delete", "Delete", "Delete", 0, 46 },
		{ "up", "ArrowUp", "ArrowUp", 0, 38 },
		{ "down", "ArrowDown", "ArrowDown", 0, 40 },
		{ "left", "ArrowLeft", "ArrowLeft", 0, 37 },
		{ "right", "ArrowRight", "ArrowRight", 0, 39 },
		{ "home", "Home", "Home", 0, 36 },
		{ "end", "End", "End", 0, 35 },
		{ "pageup", "PageUp", "PageUp", 0, 33 },
		{ "pagedown", "PageDown", "PageDown", 0, 34 },
		{ " ", " ", "Space", " ", 32 },
		{ 0, 0, 0, 0, 0 }
	};
	int mods = 0, i, n;
	const char *k = key;
	char one[8];

	for (;;) {
		if (!strncmp(k, "shift-", 6)) {
			mods |= 8;
			k += 6;
		} else if (!strncmp(k, "ctrl-", 5)) {
			mods |= 2;
			k += 5;
		} else if (!strncmp(k, "alt-", 4)) {
			mods |= 1;
			k += 4;
		} else {
			break;
		}
	}
	for (i = 0; ks[i].nm; i++)
		if (!strcmp(k, ks[i].nm)) {
			wb_keyev(t, ks[i].text && !mods ? "keyDown" : "rawKeyDown",
				 ks[i].key, ks[i].code, ks[i].vk,
				 mods ? 0 : ks[i].text, mods);
			wb_keyev(t, "keyUp", ks[i].key, ks[i].code, ks[i].vk, 0, mods);
			t->dirty = 1;
			return HIBR_OK;
		}
	wb_utf8(k, &n);
	if (k[n] || !*k) {
		wb_err(HIBR_LERR, "web: no key %s", key);
		return HIBR_FAIL;
	}
	memcpy(one, k, (size_t)n);
	one[n] = 0;
	if (mods & 3) {
		int vk = (one[0] >= 'a' && one[0] <= 'z') ? one[0] - 32 : one[0];
		wb_keyev(t, "rawKeyDown", one, "", vk, 0, mods);
		wb_keyev(t, "keyUp", one, "", vk, 0, mods);
	} else {
		wb_keyev(t, "keyDown", one, "", 0, one, mods);
		wb_keyev(t, "keyUp", one, "", 0, 0, mods);
	}
	t->dirty = 1;
	return HIBR_OK;
}

/* Text typed into whatever has the focus. */
int wb_type(wb_tab *t, const char *text)
{
	str p;
	jv *r;

	s_init(&p);
	s_cat(&p, "{\"text\":");
	jv_quote(&p, text);
	s_cat(&p, "}");
	r = wb_call("Input.insertText", p.p, t->session);
	s_free(&p);
	if (!r)
		return HIBR_FAIL;
	jv_free(r);
	t->dirty = 1;
	return HIBR_OK;
}

/* Back (d -1) or forward (d 1) in a tab's history, or reload (d 0). */
int wb_hist(wb_tab *t, int d)
{
	jv *r, *ents;
	int cur, to;
	str b;

	if (!d) {
		r = wb_call("Page.reload", "{}", t->session);
		if (!r)
			return HIBR_FAIL;
		jv_free(r);
		t->loading = 1;
		t->dirty = 1;
		return HIBR_OK;
	}
	r = wb_call("Page.getNavigationHistory", "{}", t->session);
	if (!r)
		return HIBR_FAIL;
	cur = (int)jv_num(jv_path(r, "result.currentIndex"));
	ents = jv_path(r, "result.entries");
	to = cur + d;
	if (!ents || to < 0 || (size_t)to >= ents->v.n) {
		jv_free(r);
		return HIBR_FAIL;
	}
	s_init(&b);
	s_fmt(&b, "{\"entryId\":%d}", (int)jv_num(jv_get(ents->v.p[to], "id")));
	jv_free(r);
	r = wb_call("Page.navigateToHistoryEntry", b.p, t->session);
	s_free(&b);
	if (!r)
		return HIBR_FAIL;
	jv_free(r);
	t->loading = 1;
	t->dirty = 1;
	return HIBR_OK;
}

