# Follow-ups: new-user-ready

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## story review (left for later)

- 1. minor stepper/bootstrap/project.py (ticket 02): init_project crashes with an uncaught FileExistsError when `examples` or `domains/web` already exists as a plain file (reproduced: touch q2/examples, then init_project(q2)). It also does not use the new-file guard on a dangling symlink, because Path.exists() is False and write_text follows the link. The same exists() pattern is used for .env, so this is not new - guard the mkdir/write (skip and leave the file out of `made`) if the "never overwrites what the user has" promise should hold here. (rule: CLAUDE.md: no rule; general correctness at a boundary) (feature review)
- 2. minor stepper/ui/templates/flows.html + stepper/ui/browser_install.py (ticket 03): after one successful install the state stays "passed" until the server restarts, and the `elif` order shows "Browser installed" instead of any notice, even if browser_preflight() still reports a reason (for example the revision still differs). The user then has no button and no reason. Show the reasons again when state is "passed" and they are non-empty. (no rule) (feature review)
- 3. minor stepper/ui/templates/flows.html (ticket 03): when playwright itself is not importable, browser_preflight returns "pip install -r requirements.txt" and the page still offers "Install browser", which runs `python -m playwright` and can only fail. Hide the button for that reason or accept it. (no rule) (feature review)
- 4. minor stepper/bootstrap/browser.py (ticket 01): in the piped path, if `on_line` raises, the loop exits and the child is left running and unreaped. The UI's on_line cannot raise, so this is theoretical. (no rule) (feature review)
- 1. minor stepper/ui/app.py (ticket 03): flows_page calls launch.browser_preflight() directly; the ticket said to run it in asyncio.to_thread. The handler is a sync def, which Starlette already runs in a threadpool, so it does not block the loop - no change needed, only noting the difference. (no rule) (feature review)

## 05-clean-install-check (left for later)

- 1. minor scripts/clean_install_check.sh: `"$STEPPER" ui --stop` runs bare under set -e; if it returns 1 the script aborts before the ui.log dump. Run it as `|| stop_failed=1` and decide after the log. (no rule) (pair review)
- 2. minor scripts/clean_install_check.sh: the pass check `([0-9]+)/\1 passed` also accepts `0/0 passed`; require a non-zero count or `(0 failed)`. `\1` in grep -E is an extension. (no rule) (pair review)
- 3. minor scripts/clean_install_check.sh: the curl poll has no --max-time; add `--max-time 3`. (no rule) (pair review)
- 4. minor scripts/clean_install_check.sh: a relative BROWSER_EXECUTABLE_PATH breaks after `cd "$TMP"`; resolve it first or reject it. (no rule) (pair review)
