/* A fixture of the suite's: `closerest A B` forks a helper, has it call
   hibr_closerest(A, B), and prints which descriptors above the standard
   three the helper still holds, so a check reads the result rather than the
   call (Gitea #726). */
#include "hibr.h"
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

/* closerest A B: the descriptors left open in the helper. */
int m_closerest(sh *s, int ac, char **av)
{
	pid_t p;
	int w = 0, fd;
	struct stat st;

	(void)s;
	if (ac < 3)
		return HIBR_FAIL;
	fflush(0);
	p = fork();
	if (p < 0)
		return HIBR_FAIL;
	if (p == 0) {
		hibr_closerest(atoi(av[1]), atoi(av[2]));
		for (fd = 3; fd < 1024; fd++)
			if (fstat(fd, &st) == 0)
				printf("%s%d", w++ ? " " : "", fd);
		printf("\n");
		fflush(stdout);
		_exit(0);
	}
	waitpid(p, &w, 0);
	return HIBR_OK;
}

const hibr_bi closerest_bi[] = {
	{ "closerest", m_closerest, "closerest A B -- what hibr_closerest leaves open" },
	HIBR_BI_END
};

HIBR_MODULE("closerest", "1.0", "hibr_closerest in a helper", closerest_bi, 0, 0);
