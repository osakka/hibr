#ifndef HIBR_PRI_H
#define HIBR_PRI_H

#include "hibr.h"
#include <signal.h>
#include <stdio.h>

#define T_EOF 0
#define T_WORD 1
#define T_NL 2
#define T_SEMI 3
#define T_AMP 4
#define T_PIPE 5
#define T_AND 6
#define T_OR 7
#define T_LP 8
#define T_RP 9
#define T_LT 10
#define T_GT 11
#define T_APP 12
#define T_DIN 13
#define T_DOUT 14
#define T_RW 15
#define T_HERE 16
#define T_DSEMI 17
#define T_SEMIAMP 18
#define T_DSEMIAMP 19
#define T_HERES 20
#define T_ARITH 21
#define T_PIPEAMP 22

typedef struct lex lex;

/* The checks strict can ask for, per file -- see docs/adr/0023. */
#ifndef SF_FN
#define SF_FN 1
#define SF_VAR 2
#define SF_EXP 4
#endif
typedef struct sfe { const char *src; int fl; } sfe;
struct lex {
	sh *s;
	arena *a;
	const char *p, *e, *tkb;
	word *w;
	int tk, fd, nb, more, err, dash, both, clob, depth;
	char *fdvar;
	const char *errmsg, *errat;
	unsigned errln, errcol;
	void (*observe)(void *, const void *, const char *, const char *);
	void *observer;
	vec hq;
	const char *lnp, *bol;
	unsigned ln;
};

ssize_t io_rdall(int fd, void *buf, size_t n);
char *slurp(FILE *f);
void lg_jstr(str *o, const char *t);

unsigned vh(const char *k);
var *v_find(sh *s, const char *k);
var *v_findr(sh *s, const char **nm);
int v_assign(sh *s, const char *k, const char *v, int ex, int keep);
extern int rd_shut;
int rd_gone(const char *who);
#ifndef HIBR_DEFPATH
#define HIBR_DEFPATH "/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin"
#endif
#ifndef NK_NONE
#define NK_NONE 0
#define NK_ALIAS 1
#define NK_KEYWORD 2
#define NK_FUNC 3
#define NK_MODBI 4
#define NK_BUILTIN 5
#define NK_FILE 6
#endif
#ifndef HIBR_RXTMP
#define HIBR_RXTMP "\001rx"
#endif
#ifndef HIBR_FNSELF
#define HIBR_FNSELF "\001fnself"
#endif
void v_del(sh *s, const char *k);
void v_env(sh *s);
int v_envat(vec *extra, const char *k);
char **v_envp(sh *s, vec *extra);
void envfree(char **e);
const char *sh_ifs(sh *s);
void v_names(sh *s, const char *pre, vec *out);
unsigned v_tycode(const char *nm);
const char *v_tyname(unsigned at);
const char *v_coerce(sh *s, var *e, const char *v, str *tmp);
void v_pos(sh *s, int ac, char **av);
void v_free_el(var *v);
void v_arr(sh *s, const char *k, vec *vals);
long v_arrnext(sh *s, const char *nm);
long v_nextk(ent *m);
void arr_uniq(vec *in, vec *out);
void v_setel(sh *s, const char *k, long i, const char *val);
const char *v_getel(sh *s, const char *k, long i);
size_t v_alen(sh *s, const char *k);
ent *mp_find(ent *m, const char *k);
ent *v_walk(var *v, char **ks, int nk, int make);
ent *v_path(sh *s, const char *nm, char **ks, int nk, int make);
int b_json(sh *s, int ac, char **av);
int sx_out(sh *s, const char *nm, const char *v);
size_t sx_u8len(const char *p);
#ifdef HIBR_CENSUS
void ce_exp(sh *s, const char *kind, const char *t, size_t n);
#endif
int b_str(sh *s, int ac, char **av);
int b_arr(sh *s, int ac, char **av);
int b_arr1(sh *s, int ac, char **av);
ent *mp_add(ent **m, unsigned *n, const char *k);
void mp_free(ent *m);
/* A map's own index and tail (Gitea #73): kept in the chain's first entry,
   so only these touch them. mp_del is the one way to remove an entry. */
int mp_del(ent **head, unsigned *n, const char *k);
ent *mp_tail(ent *h);
mix *mp_ixnew(size_t n);
long mp_num(const char *k, int *odd);
int v_append(sh *s, const char *k, const char *add);
void mp_ixput(mix *x, ent *e);
void mp_ixbuild(ent *h, size_t n);
ent *mp_ixfind(mix *x, const char *k);
void mp_ixdel(ent *h, ent *e);
const char *v_getp(sh *s, const char *nm, char **ks, int nk);
void v_setp(sh *s, const char *nm, char **ks, int nk, const char *val);
size_t v_count(sh *s, const char *nm, char **ks, int nk);
void v_list(sh *s, const char *nm, char **ks, int nk, vec *out, int keys);
int v_delp(sh *s, const char *nm, char **ks, int nk);
#ifndef PF_STOP
#define PF_STOP 1
#define PF_OCT 2
#define PF_OCTB 4
#endif
#ifndef PF_CTL
#define PF_CTL 8
#endif
const char *pf_uni(str *o, const char *p, int fl);
int pf_esc(str *o, const char *p, int fl);
int pf_ctl(int c);

int ismeta(int c);
int isname(const char *t);
int b_refok(const char *t);
void lx_init(lex *l, sh *s, const char *src);
int lx_next(lex *l);
word *lx_word(lex *l, int dq);
char *lx_span(lex *l);
const char *sk_bal(lex *l, const char *p, char o, char c, int dq);
const char *sk_cmd(lex *l, const char *p);
#ifndef HIBR_XBRK
#define HIBR_XBRK 16
#endif
#ifndef HIBR_XSUB
#define HIBR_XSUB 32
#endif
#ifndef X_MEXP
#define X_MEXP 4
#endif
extern unsigned x_brkn;
node *p_list(lex *l);
const char *sk_brace(lex *l, const char *p, int *d);
char *lx_arrow(lex *l);
word *lx_sub(lex *l, const char *b, const char *e, int dq);
void lx_brace1(lex *l, part *p, const char *b, const char *e, int dq);
const char *lx_qend(const char *r, const char *e);
void lx_here(lex *l, redir *r, word *d);

char *w_lit(word *w);
int w_subx(word *w);
int w_asg(word *w);
node *hibr_parse(sh *s, const char *src, int *more);
node *p_line(lex *l);
int sh_check(sh *s, const char *src);
extern int ex_loops, ex_srcs, v_refused, ex_abline;
extern const char *x_pathover;
extern int ex_retd, ex_lastret;
int ex_flushout(const char *nm);
void ex_retnone(sh *s, const char *fn, int st);
void ex_stkinit(void *base);
extern int ex_fnok;
extern int ex_psn, ex_psmaking;
extern int ex_fnfns, ex_fnmaking, ex_fnmain, ex_fnlive;
extern const char **ex_fnv;
extern size_t ex_fnn, ex_fncap;
extern int ex_slon;
extern long long ex_slacc, ex_slbud, ex_slmax[2];
extern unsigned ex_slgen, ex_slover[2];
extern long long ex_slcpu[2];
extern pid_t ex_slpid;
long long ex_slcpums(void);
extern str ex_slwhat[2], ex_slwhere[2];
void ex_slreset(int i);
long long ex_slms(void);
int ex_slplain(const char *w);
void ex_slnote(sh *s, long long t0, long long a0, int ac, char **av);
int ex_psone(sh *s, int st);
void ex_psat(sh *s, int i, int n, int v);
var *ex_psmake(sh *s);
var *ex_fnmake(sh *s);
void ex_fnpush(sh *s, const char *nm, int isfn);
void ex_fngrow(void);
void ex_fndrop(sh *s);
void ex_fnpop(sh *s, int isfn);
int v_named(sh *s, const char *k);
extern int (*v_watchfn)(sh *s, const char *nm, const char *key, int ev);
int v_watchask(sh *s, const char *nm, const char *key, int ev);
extern int v_watchpend;
extern unsigned short v_watchbits[256];
int ex_deep(sh *s, const char *what, int fn);
void u8cased(str *o, const char *v, int up, int first);
void u8casep(str *o, const char *v, int up, int first, const char *pat);
unsigned u8case(unsigned c, int up);
void lg_jline(str *o, const char *key, const char *m);
void lg_when(FILE *o);
void lg_logat(void);
void lg_end(void);
const char *lg_name(int lv);
int lg_parse(const char *v);
int v_loglevel(sh *s);
int v_setlevel(sh *s, const char *v);
extern int pl_fd;
void pl_init(sh *s);
void pl_fini(void);
void pl_note(sh *s, const char *f, ...);
int pl_redir(sh *s, int k, const char *t);
int pl_prog(sh *s, char ***avp, const char *path);
int pl_flag(const char *a, int c);
int pl_pure(const char *nm);
int m_nodot(sh *s);
/* One walk of the module search path; see m_wstart in src/mod.c. */
struct mwalk {
	sh *s;
	const char *mp;
	int step;
	int bix;
	str d;
};
extern str m_ldwhy;
int m_ldexe(str *out);
void m_wstart(sh *s, struct mwalk *w, int bix);
const char *m_wnext(struct mwalk *w);
void m_wend(struct mwalk *w);
int m_udir(sh *s, str *out);
int m_sysdir(sh *s, str *out);
#ifndef HIBR_JKEEP
#define HIBR_JKEEP 256
#endif
#ifndef HIBR_STREAMN
#define HIBR_STREAMN 64
#endif
void p_nl(lex *l);

int ax_digit(int c, long base, long *out);
int ax_hasasg(const char *t);
long ax_run(sh *s, const char *src);
long ax_text(sh *s, part *p);
#ifndef AX_QKEY
#define AX_PLAIN 1
#define AX_QKEY 2
#define AX_RAW 3
#define AX_EMPTY 4
#endif
void xwm(sh *s, word *w, vec *out, int fl, vec *outm);
void xoutq(sh *s, vec *out, vec *outm, const char *t, size_t n);
void xpad(vec *out, vec *outm);
char *xone_q(sh *s, word *w, char **mask);
char *xone_fq(sh *s, word *w, char **mask, int fl);
size_t xtilde_asg(sh *s, word *w, str *b, str *m);
const char *xarg(sh *s, part *p, str *b, str *m, int keep);
int w_hasq(word *w);
int w_simple(word *w);
extern const char w_meta[256];
int w_simple(word *w);
char *xnum(sh *s, long v);
char *xclock(sh *s);
int xcaprun(sh *s, const char *src);
char *xcap(sh *s, const char *src);
char *xcapfile(sh *s, const char *src);
char *xpat(sh *s, word *w);
char *xonef(sh *s, word *w, int fl);
char *xone(sh *s, word *w);
char *xkey(sh *s, const char *nm, char *t);
int xassoc(sh *s, const char *nm);
const char *xbyname(sh *s, const char *r);
const char *xgetk(sh *s, const char *nm, char **ks, int nk);
const char *xgetset(sh *s, const char *nm, char **ks, int nk);
char *xkey_q(sh *s, const char *nm, char *t, const char *mk);
char *xsubend(const char *r, const char *mk);
const char *ax_qend(const char *p);
char *xquote(sh *s, const char *v, int bs);
int xqsafe(int c, int first);
char *xneg(sh *s, const char *nm, char **ks, int lvl);
char *xpsub(sh *s, part *p);
void xpsub_done(sh *s);
extern pid_t xps_pid;
extern int xps_st;
extern int jc_gone, tr_inchld;
void tr_chldmark(void);
void jc_left(sh *s);
char **xargv(sh *s, word *w, int *ac, char ***am);

/* Expand a word into fields, with no interest in which bytes were quoted. */
#ifndef xw
#define xw(s_, w_, out_, fl_) xwm((s_), (w_), (out_), (fl_), 0)
void xwb(sh *s, word *w, vec *out);
#endif

/* Add one expanded field, keeping the parallel mask vector aligned. */
#ifndef xout
#define xout(s_, out_, outm_, t_, mk_, n_) \
	do { \
		const char *xo_t = (t_), *xo_m = (mk_); \
		size_t xo_n = (n_); \
		vec *xo_v = (outm_); \
		v_add((out_), ar_dup((s_)->xa, xo_t ? xo_t : "", xo_n)); \
		if (xo_v) \
			v_add(xo_v, xo_m ? ar_dup((s_)->xa, xo_m, xo_n) : 0); \
	} while (0)
#endif
const char *gnext(const char *a, const char *close);
int gdot(const char *p, const char *t);
int gneg(const char *body, const char *close, const char *rest, const char *t);
int gext(const char *p, const char *t);
int galt(const char *body, const char *close, const char *t);
int gxrep(int op, const char *body, const char *close, const char *rest,
	  const char *t);
int gdotn(const char *p, const char *t, int dep);
int gmatch(const char *p, const char *t);
int gbrk(const char *p, unsigned c, const char **end);
int gch(const char *t, unsigned *cp);
int xfind(char *w, size_t n, size_t i, const char *pat, long len, const char *any, size_t *ms, size_t *me);
int gclass(const char *nm, size_t n, int c);
int gclassu(const char *nm, size_t n, unsigned c);
const char *xsep(sh *s, int q);
int xstar(char **ks, int nk);
int xallw(word *w);
int j_parsep(sh *s, char *nm, ent *root);
void b_unexp(sh *s, const char *nm);
int gcmp(const void *a, const void *b);

int ex_asg(sh *s, char *kv, const char *mask, int ex_flag);
char *asg_eq(sh *s, char *kv, const char *mk);
char *asg_name(char *kv);
char *asg_at(char *kv, char *p);
int ex(sh *s, node *n);
int rd_isfd(const char *t);
int rd_do(sh *s, redir *r, vec *sv);
char *fd_path(sh *s, char *t);
void rd_undo(vec *sv);
node *fn_find(sh *s, const char *nm);
int fn_isro(const char *nm);
void fn_setro(const char *nm);
int kw_name(const char *t);
int m_isload(sh *s, const char *nm, const char *path);
void m_probe(sh *s, const char *path, const char *file, str *out);
void m_putln(str *out, const char *fmt, ...);
void m_bound(sh *s, str *o);
int m_cmp(const void *a, const void *b);
void m_scan(sh *s, const char *dir, vec *seen, str *out);
void m_avail(sh *s);
void m_apifree(sh *s);
void exhook_run(sh *s);
int m_need(sh *s, const char *nm);
void *m_offered(sh *s, const char *nm, unsigned ver, int *wrong);
int m_saysso(const char *path, const char *key, int bi);
int m_seek(sh *s, const char *dir, const char *key, int bi);
int m_dirsos(const char *dir, vec *names);
void m_dirfree(vec *names);
void m_pathin(str *o, const char *dir, const char *nm);
void *m_descopen(const char *path, const hibr_mod **d);
int m_findbi(sh *s, const char *nm);
int cmd_what(sh *s, const char *nm, int vb);
int nm_kind(sh *s, const char *nm, int nofn, char **path);
int b_command1(sh *s, int v, int vb, int ac, char **av);
void al_print(const char *k, const char *v);
int al_cmp(const void *a, const void *b);
int al_del(sh *s, const char *k);
int fn_call(sh *s, node *f, int ac, char **av);
const char *hsh_get(sh *s, const char *nm);
void hsh_clear(sh *s, const char *nm);
void hsh_put(sh *s, const char *nm, const char *path);
char *findx(sh *s, const char *nm);
char *findr(sh *s, const char *nm);
void fn_hash(sh *s);
void sh_sfl(sh *s);
int v_strict(sh *s, const char *k);
int v_shellvar(const char *k);
int asg_local(sh *s, const char *k);
const char *sh_where(sh *s);
int b_strict(sh *s, int ac, char **av);
unsigned lx_line(lex *l);
node *fn_hfind(sh *s, const char *nm);

int j_isnum(const char *p);
struct sav { char *k, *v; unsigned ex, sc, fix, xk; var *w; size_t kc; };
struct sav *asv_new(const char *k);
void asv_put(struct sav *sv);

const char *asg_keep(sh *s, vec *old, const char *k, int sc);
void asg_push(sh *s, vec *asg, vec *old, vec *env, int sc);
void asg_fix(const char *k);
void asg_xkeep(const char *k);
int asg_inherit(sh *s, vec *fr, const char *k);
void asg_arrfix(sh *s, struct sav *sv);
void asg_scalfix(sh *s, struct sav *sv);
int asg_hide(sh *s, vec *old, const char *k);
int asg_wasex(vec *old);
long pf_arg(const char *arg, int uns);
int xifsnws(const char *ifs);
int xifsat(const char *b, const char *m, size_t i, const char *ifs);
int xifsws(const char *b, const char *m, size_t i, const char *ifs);
int xifs(const char *b, const char *m, size_t n, size_t *p, const char *ifs,
	 size_t *fs, size_t *fe);
void ex_arrasg(sh *s, node *f);
void ex_arrlate(sh *s, node *n);
int ex_arrro(sh *s, node *n);
char *ex_arrnm(sh *s, node *d);
int v_dyn(sh *s, const char *k, const char *v);
const char *sr_name(sh *s, const char *path);
const char *fn_src(sh *s, node *f);
var *v_take(sh *s, const char *k);
void v_back(sh *s, var *v);
void asg_pop(sh *s, vec *old);
void asg_back(sh *s, struct sav *sv);
long long bi_ms(void);
long bi_rddgram(int fd, int delim, int want, int exact, str *b, long long dl,
		int *tout);
int bi_argk(const char *nm);
int w_assign(word *w);
int w_bind(word *w);
void ex_bind(sh *s, node *n);
#ifndef HIBR_RNGW
#define HIBR_RNGW
struct rngw { unsigned lo, hi; int w; };
#endif
extern const struct rngw u8wtab[];
extern const size_t u8wtab_n;
size_t u8n(const char *t, size_t n);
size_t u8off(const char *t, size_t n, size_t c);
char *bi_keys(sh *s, char *word, const char *mk, vec *ks, char **ke);
void bi_unkeys(char *br, char *ke);
char *bi_chain(sh *s, char *word, char *br, const char *mk, vec *ks, int how);
int bi_setk(sh *s, char *nm, const char *mk, const char *val);
const char *bi_getk(sh *s, const char *nm);
void b_decl1(sh *s, var *v, str *o, int set);
void b_qval(sh *s, str *o, const char *v, int set);
void b_qkey(sh *s, str *o, const char *k, int assoc);
void b_flags(var *v, str *f);
int pr_esc(sh *s, str *o, const char *p);
void b_vlist(sh *s, str *o, int which, int set);
void b_out(sh *s, str *o);
int b_declf(sh *s, int full, int ac, char **av, int i, str *o);
int b_decl(sh *s, int ac, char **av);
int b_ro(sh *s, int ac, char **av);
int b_local(sh *s, int ac, char **av);

struct signm { const char *nm; int sig; };
extern const struct signm jc_sigs[];

void tr_init(sh *s);
int tr_wasign(int sig);
void tr_run(sh *s);
void tr_exit(sh *s);
void tr_debug(sh *s, const char *what);
void tr_return(sh *s);
void tr_fork(sh *s);
void tr_child(sh *s, int jc);
void tr_nojobs(sh *s);
void tr_bgign(sh *s);
int b_execfail(sh *s, int rc);
int tr_waitsig(sh *s);
void jc_blk(sh *s, sigset_t *old);
void jc_sleep(sigset_t *old);
void tr_fini(sh *s);
int tr_pending(void);
int tr_ispend(int sig);
void tr_show(sh *s, int g);
int b_trap(sh *s, int ac, char **av);
int b_fail(sh *s, int ac, char **av);
int b_try(sh *s, int ac, char **av);
void tr_err(sh *s, int st);
int b_printf(sh *s, int ac, char **av);
int b_match(sh *s, int ac, char **av);
int b_rsub(sh *s, int ac, char **av);
int b_ret(sh *s, int ac, char **av);
char *cwd(void);
int b_cd(sh *s, int ac, char **av);
int b_alias(sh *s, int ac, char **av);
int b_unalias(sh *s, int ac, char **av);
const char *dir_at(sh *s, long k);
const char *xtilde1(sh *s, const char *t, size_t n);
int b_dirs(sh *s, int ac, char **av);
int b_pushd(sh *s, int ac, char **av);
int b_popd(sh *s, int ac, char **av);
int dir_idx(const char *w, long *k);
long dir_pos(sh *s, long k);
int dir_cd(sh *s, const char *d);
int sc_refuse(FILE *f, const char *nm);
void on_hup(int sig);
void sh_hupnow(sh *s);
void mem_tune(void);
void sh_fini(sh *s);
void tr_hupdfl(void);
void sh_hangup(sh *s);
const char *al_get(sh *s, const char *k);
int al_busy(sh *s, const char *k);
int al_run(sh *s, const char *body, int ac, char **av, char **am);
void al_fini(sh *s);
char *pr_make(sh *s, const char *ps);
char *pr_hook(sh *s);
void rc_load(sh *s);
int rc_one(sh *s, const char *path);
void rc_login(sh *s);
void rc_logout(sh *s);
void al_quote(str *o, const char *a, const char *mk);
int b_command(sh *s, int ac, char **av);
int cmd_ext(sh *s, char **av, const char *who);
int b_mkdir(sh *s, int ac, char **av);
int b_rm(sh *s, int ac, char **av);
int b_mv(sh *s, int ac, char **av);
int b_shopt(sh *s, int ac, char **av);
int b_ulimit(sh *s, int ac, char **av);
int ul_res(int c);
const char *ul_name(int c);
long ul_scale(int c);
void ul_show(int c, int hard, int label);
int sh_optfix(const char *nm);
unsigned sh_optbit(const char *nm);
int *sh_optflag(sh *s, const char *nm);
int sh_optget(sh *s, const char *nm);
int sh_optset(sh *s, const char *nm, int on);
const char *sh_optltr(int c);
int sh_optch(sh *s, int c, int on);
char *sh_dash(sh *s);
char *sh_exe(void);
void sh_optlist(sh *s, int style);
void sh_opt1(sh *s, str *o, const char *nm, int style);
int b_builtin(sh *s, int ac, char **av);
int b_umask(sh *s, int ac, char **av);
int b_times(sh *s, int ac, char **av);
int b_slowest(sh *s, int ac, char **av);
extern long hs_count;
void bi_tvfmt(str *o, long sec, long usec);
void bi_tione(str *o, long long us, int prec, int lng);
int bi_tifmt(str *o, const char *f, long long *t);
int ex_time(sh *s, node *n, int t);
int ex_why(const char *nm, const char *who);
void ex_noshebang(sh *s, const char *path, char **av, char **env);
#ifndef HIBR_SHEBANGN
#define HIBR_SHEBANGN 80
#endif
void v_arrput(sh *s, const char *k, vec *vals, vec *keys, long nx);
void v_arrk(sh *s, const char *k, vec *vals, vec *keys);
int b_getopts(sh *s, int ac, char **av);
int b_disown(sh *s, int ac, char **av);
int b_let(sh *s, int ac, char **av);
typedef struct { char **v; int n; int i; int err; int d; } tex;
void xposlist(sh *s, vec *lst);
void xslice(sh *s, part *p, size_t n, long *off, long *len);
void xaslice(sh *s, part *p, char **ks, int nk, vec *lst, long *off, long *len);
int xlistok(sh *s, part *p, vec *lst, size_t from, int star);
int xposok(sh *s, part *p);
int t_one(const char *op, const char *a);
int t_isun(const char *w);
int t_isbin(const char *w);
int tx_prim(tex *t);
int tx_and(tex *t);
int tx_or(tex *t);
int t_two(const char *a, const char *op, const char *b);
int t_int(const char *a, long *v);
int bi_num(const char *who, const char *w, long *v);
int bi_loops(sh *s, const char *who, int ac, char **av);
int bi_many(sh *s, const char *who);
long ax_big(const char *p, const char *e);
int t_isset(sh *s, const char *w, const char *mk);
int t_cmp(long x, const char *op, long y);
int cx_files(const char *a, const char *op, const char *b);

int b_match(sh *s, int ac, char **av);
int hx_other(const char *line, const char *p);
char *hx_expand(sh *s, const char *line, int *changed, int *bad);
void pt_init(int ac, char **av);
void pt_claim(void);
/* What the kernel's own process name holds: TASK_COMM_LEN, 16 bytes with
   the terminator, which is what `top`, htop's default column, `pgrep` and
   `killall` read. Named here because pt_rename is the only thing that may
   know it, and because passing a longer name silently cuts it mid-word --
   which is what made every part of a desktop unreadable there (Gitea #168). */
#ifndef HIBR_COMM
#define HIBR_COMM 16
#endif

void pt_rename(const char *shortnm, const char *name);
void sh_proctitle(sh *s);
#ifndef MD_OFF
#define MD_OFF 0
#define MD_AFTER 1
#define MD_BEFORE 2
#endif
extern int m_ldmode;
int m_ldwhen(sh *s);
const char *m_bixfind(sh *s, const char *nm);
int m_bixprov(sh *s, const char *nm);
int m_ldauto(sh *s, const char *nm);
int b_title(sh *s, int ac, char **av);
int b_opt(sh *s, int ac, char **av);
int op_isty(const char *w);
int b_args(sh *s, int ac, char **av);
void op_clear(sh *s);
int net_is(sh *s, const char *p);
int net_sch(sh *s, const char *p);
const char *net_schnm(sh *s, const char *p);
int net_open(sh *s, const char *p);
int net_dial(const char *host, const char *port, int udp);
int net_isdgram(int fd);
int net_pending(int fd, str *b);
ssize_t net_trywr(int fd, const char *buf, size_t n);
void net_pqdrop(int fd);
int net_fdarg(const char *t, int *fd);
void sc_fini(sh *s);
int b_connect(sh *s, int ac, char **av);
int b_listen(sh *s, int ac, char **av);
int b_coproc(sh *s, int ac, char **av);
void cp_slot(sh *s, const char *nm, const char *key, int idx, int fd);
int b_accept(sh *s, int ac, char **av);
int b_send(sh *s, int ac, char **av);
int b_recv(sh *s, int ac, char **av);
int ed_search(sh *s, str *b, size_t *pos);
int ty_ok(const char *ty, const char *v);
extern sh *lg_sh;
void sh_agent(sh *s);
extern int jc_tmo;
extern vec jc_fgst;
long jc_waitt(sh *s, long wp, long kp, int *w, int fl);
long jc_fork(sh *s);
void jc_tkill(long kp, int sig);
long jc_limit(sh *s);
extern unsigned lg_ln, lg_col;
int ty_is(const char *ty, size_t n, const char *nm);
int ty_code(const char *ty);
int ty_fast(int f, const char *v);
#ifndef TY_REST
#define TY_REST 1
#define TY_INT 2
#define TY_NUM 4
#define TY_PATH 6
#define TY_COPY 8
#define TY_KIND 14
#define TY_OPT 16
#endif
void v_copy(sh *s, const char *dst, const char *src);
void v_copyp(sh *s, const char *dst, char **ks, int nk, const char *src);

const hibr_bi *bi_find(const char *nm);
void mx_stale(void);
void mx_build(sh *s);
const hibr_bi *m_find(sh *s, const char *nm);
int m_load(sh *s, const char *path);
int m_drop(sh *s, const char *nm);
int m_dropall(sh *s);
void m_list(sh *s);
void m_fini(sh *s);
void m_help(sh *s);

int b_src(sh *s, int ac, char **av);
int b_need(sh *s, int ac, char **av);
int b_app(sh *s, int ac, char **av);
char *rdline(FILE *f);
char *in_line(int fd, int seek);
const char *ed_esc(const char *p);
void relay_detach(int a, int b);
struct hksave { int st, stop, intry, bind, xerr, brk, cont, ret, quit; };
void hk_save(sh *s, struct hksave *h);
void hk_restore(sh *s, struct hksave *h);
int ed_init(sh *s);
int ed_cols(void);
char *ed_line(sh *s, const char *ps);
extern char *ed_rtext;
void ed_fini(sh *s);
void hs_add(sh *s, const char *line);

#define J_RUN 0
#define J_STOP 1
#define J_DONE 2

struct job {
	int id, bg, state, np, ndone, st, fail, note, grp;
	long pgid, last;
	char *tx;
};

void jc_init(sh *s);
job *jc_new(sh *s, const char *tx, int bg);
pid_t jc_who(job *j);
int jc_kill(job *j, int sig);
void jc_pid(sh *s, job *j, long p);
int jc_fg(sh *s, job *j);
void jc_bgnote(sh *s, job *j);
void jc_poll(sh *s, int report);
void jc_tidy(sh *s);
long jc_anyone(sh *s, int *w);
void jc_fini(sh *s);
void jc_drop(sh *s, job *j);
int b_jobs(sh *s, int ac, char **av);
int b_fg(sh *s, int ac, char **av);
int b_bg(sh *s, int ac, char **av);
int b_wait(sh *s, int ac, char **av);
int b_kill(sh *s, int ac, char **av);

#endif
