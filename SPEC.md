# SPEC: crew-claude, Claude Code agent teams in Docker jails and on the web

crew-claude is a Python launcher that starts Docker jails, and the harness Claude Code runs with in them: prompts,
managed settings, skills and a guard hook. A Claude Code plugin, `skills-version/`, runs the same team in Claude Code
on the web without a jail (§10).

## Decisions

D10, D11 and D25 are retired.

- **[D1]** One Docker jail per project.
- **[D2]** One Claude config directory, and so one login, per project.
- **[D3]** Two settings size the work on a task: the tier, for how likely the model is to get it wrong, and the
  second opinion, for whether a competent agent could reasonably do something else (§6.1). Each is the higher of what
  you ask for and what `crew-lead` judges the task needs. The level numbers name the pairs of settings, and coding
  and research can start at level 2, on Sonnet.
- **[D4]** One context per Claude account.
- **[D5]** No quota guard.
- **[D6]** Sessions run in `bypassPermissions` mode.
- **[D7]** `crew-lead` makes the worktrees, without Claude Code's worktree isolation.
- **[D8]** Claude Code's auto memory is off.
- **[D9]** Every session loads the base rules for AI agents in full.
- **[D12]** The project, its command and its state directory are named `crew-claude`.
- **[D13]** Agents and skills live in the managed scope.
- **[D14]** The MCP servers of a jail are Tokensave and those of the context's MCP file, and only `crew-lead` calls
  the latter. A repository adds none.
- **[D15]** The base rules for AI agents in a jail are the harness's `rules.md`. This repository's `AGENTS.md` holds
  the rules for work on crew-claude and stays out of the jails.
- **[D16]** The image carries Go.
- **[D17]** A jail uses the Tokensave index that a checkout already has.
- **[D18]** A jail works on the repository itself, with no clone, and gets read-only the existing files of `.git` that
  make host Git run a command. crew-claude creates no file there and accepts the routes that stay open.
- **[D19]** Habits are imported from user scope.
- **[D20]** `crew-lead` has every Tokensave edit, and a worker its edits by path in its worktree. Tokensave's other
  tools that write are denied.
- **[D21]** The risks that §8 marks with it are accepted.
- **[D22]** Every Git and GitHub action outside a run's scratch work has a mode for each project: `deny`, `ask` or
  `auto`, and `ask` by default (§6.6). crew-claude denies no action of its own accord: you can allow any of them, merging a
  pull request included. Only `crew-lead` acts, and workers, reviewers and the judge push and post nothing.
- **[D23]** The modes are a JSON file in the context's memory, named by the GitHub `owner/repo` of the remote
  `origin`, so every checkout of a repository in the context shares them. A project without such a remote uses its
  slug. Another repository of the project on GitHub has a file of its own, and the hook refuses an action on a
  repository outside the project (§6.6). `crew-lead` writes a mode only on your word, and offers `auto` after you
  approve an `ask` action.
- **[D24]** Every reviewer and judge is on the tier of the workers whose work it reads, so a model reviews and
  judges work of its own tier. [D26] and [D37] are the exceptions.
- **[D26]** A request on the `top` tier uses it until Anthropic serves no more of its model, and the `frontier`
  tier finishes it. A safety switch or an availability fallback of one agent does not end the tier's use.
- **[D27]** Every jail runs without SELinux separation (`--security-opt=label=disable`).
- **[D28]** `crew-lead` runs on the `frontier` tier. Its own token use is small next to the workers', and its choices
  (the settings of a task, the prompts it writes, design talks with you) set what the rest of a run costs.
- **[D29]** Every project jail, of every context, uses one npm cache. It is the first writable state that all project
  jails share, so it weakens [D1] (§8). Gradle's user home stays in each project's home: Gradle does not support one
  shared across containers (§3).
- **[D30]** In a project whose file sets `signed-commits`, `crew-lead` pushes only signed commits. The jail has no
  gpg, so you sign the delivered commits on the host with the commands `crew-lead` gives you.
- **[D31]** The guard hook refuses a Bash command whose Git or GitHub action is set to `deny`, every such action of
  a worker, reviewer or judge, and their changes to branches outside their own attempt. It reads the command as Bash
  splits it, so it catches the usual forms and misses others (§6.6). `ask` and `auto` are prompted.
- **[D32]** The rules apply in this order: the project's own (`AGENTS.md`, `CLAUDE.md`), crew-claude's jail rules, your
  preferences, the base rules. Where a project's rule disagrees with your settings (your preferences or the project's
  file of §6.6), `crew-lead` raises it and you settle it before the action it affects, since the answer depends on
  the project; until then no agent does what only one of them allows. No file moves what the jail enforces, who
  acts, or what needs your word (§7): a project's rule never stands for your word, and the project's file changes
  only on it.
- **[D33]** Fast-forwarding a local branch to its own remote branch (`pull`) and merging into a local branch
  (`merge`) are actions of their own, apart from `rewrite`, so a project can allow a pull without allowing a merge.
  A `git pull` that can make a merge commit is a `merge`, and `git pull --rebase` of the branch's own remote branch
  replaces its commits, so it is a `rewrite`.
- **[D34]** A project's file can name how its pull requests and local branches are merged. The guard hook refuses a
  merge by another method, or by one it cannot tell, where it reads the command (§6.6), also when `merge` or
  `pr-merge` is `auto`. A fast-forward pull of a branch's own remote branch takes no method.
- **[D35]** The guard hook refuses a Bash command that names `git` or `gh` and that it cannot read, for every agent
  and whatever the modes, and its refusal says how to write the command so that it can (§6.6).
- **[D36]** A project's file can name the Git identity of its commits, which agents then set on each command. It
  changes only on your word, and a repository's rule never sets it: when one names another identity, `crew-lead`
  asks you before anyone commits.
- **[D37]** The `top` tier takes a second opinion (level 7), which runs only on your word, like level 6. Its judge
  is on the `frontier` tier, so the team has no `top` judge.
- **[D38]** Code with a second opinion gets two plans and one implementation, because two implementations of one
  plan come out nearly the same and double the cost. The planner whose plan the judge picks implements it, in a
  worktree that `crew-lead` makes then (§6.2). [D26] is the exception.
- **[D39]** Research with a second opinion settles what two answers dispute in at most two further rounds on the
  disputed claims alone, by the same workers and reviewers (§6.3). What is still disputed then is reported as open:
  a third answer would cost a full run and need not settle it.
- **[D40]** A worker checks its work by its reviewer's questions and runs the project's checks before it reports, and
  fixes what it finds, so fewer attempts need a fix round, which costs a second stretch of the worker and a second
  review in sequence. The questions are written once and rendered into both prompts (§5.2). The reviewer still runs
  the checks itself, and of the worker's account it gets only the reasons against its findings [D42].
- **[D41]** Independent tasks of one request run as separate runs at the same time, each with its own settings, run
  directory, worktrees, delivery branch and run record, and nothing integrates them (§6). Tasks that touch the same
  files are not independent.
- **[D42]** An attempt at code is reviewed one commit at a time while its worker makes the next, at every level that
  codes, so a finding comes back while the worker still has its context (§6.2). The worker is at most one step ahead
  of the step under review. Every finding goes back to the worker once, and a blocker or major finding that comes
  back ends the attempt. The worker folds its fix commits into the commits they fix after the last step, and the
  reviewer approves that history. A fix commit takes no version bump of its own, since it becomes part of the commit
  it fixes. Plans and research answers keep one review with one fix round.
- **[D43]** A Claude Code plugin in `skills-version/` runs the lead's strategy in cloud sessions, where no jail, guard
  hook, managed settings or memory exist (§10). Its lead runs on the session's model, Sonnet 5.6, and its agents on two
  tiers, `standard` (Sonnet 5.6) and `frontier` (Opus 5.6), with levels 1 to 5. Its lead pushes every approved
  delivery branch, never to the default branch, unless the repository's rules want your word for a push, which it then
  asks for: a reclaimed cloud VM loses work that was not pushed.
- **[D44]** The plugin's lead ends a turn only while an agent it started runs or while it waits for your answer, and
  its last message starts with `Crew report:`, which `/goal` can wait for (§10). An objective is a request that the
  lead splits into runs, each from the commit the run before delivered, until it holds, until a run delivers nothing,
  or until only you can decide. An objective has one delivery branch, which each run moves forward by fast-forward and
  pushes without force.

## 1. Goal

A team of AI agents that you can point at any project on your Linux machine, for personal or company
work. The team runs only on Claude models, through the `claude` CLI and a Claude Max login.

- `crew-lead` decides how much each task needs: an answer, one worker, or two workers and a judge. It sets the tier
  and the second opinion (§6.1), each the higher of what you asked for and what it judges the task needs.
- Code is never delivered without review. A reviewer of the worker's tier checks each attempt **[D24]**, except when
  Fable runs out **[D26]**. With a second opinion a reviewer also checks each of the two plans, and a judge picks
  one or rejects both **[D38]**.
- A worker that finds its task harder than it looked says so, and the lead raises the setting its finding names.
- You log in once per project **[D2]**. A project's Claude config directory, with its sign-ins to MCP servers and its
  session history, is its own.
- Work happens in Git worktrees outside the repository, inside a container jail per project. crew-claude writes nothing
  of its own into a repository's files. In `.git` it adds Git's own `hooks/` and `worktrees/` when they are
  missing (§3).
- Each context (personal, company) has its own Claude account, settings and memory **[D4]**.
- The plugin of §10 brings the lead, the levels, the reviews and the judge to cloud sessions of Claude Code on the web,
  without the jail and its memory **[D43]**.

## 2. Non-goals

- No fork or wrapper of Claude Code. crew-claude runs the stock `claude` CLI; the plugin of §10 adds skills and agents
  to it and changes none of its code.
- No Agent SDK. No Anthropic API keys and no API billing.
- No agent teams. They are experimental [agent-teams], and subagents are enough.
- No Docker inside jails, no egress allowlist, no enterprise sandboxing.
- No quota tracking **[D5]**. `crew-lead` ignores the Max quota and runs stop when Claude Code reaches the limit
  [plan]. `runs.jsonl` records tokens and durations (§6.2), no prices.
- No issue queue and no multi-user features.
- No guarantees of the flow enforced by code inside the jail: flow rules are prompts. The hard boundaries are mounts,
  which login is present, tool lists, the deny rules of the managed settings and the guard hook (§5.2).

## 3. Architecture

```
HOST
├─ ~/.crew-claude/config/<context>/<slug>/ CLAUDE CONFIG DIR of a project: .credentials.json (the login),
│                                          .claude.json, settings.json, rules/, session history
│                                          (projects/<path>/); maintain/ in place of <slug> for the
│                                          maintain session
├─ ~/.crew-claude/contexts/<context>.json  yours: model per tier, effort per role, extra settings
├─ ~/.crew-claude/mcp/<context>.json       yours, optional: the external MCP servers of the context (§5.3)
├─ ~/.crew-claude/projects/<slug>          one line: the project's context
├─ ~/.crew-claude/shared/                  HARNESS (owned by the package): CLAUDE.md, rules.md,
│                                          managed-settings.json, hooks/, skills/,
│                                          prompts/{lead,maintain,worker,reviewer,judge}.md,
│                                          prompts/checklists/{code,plan,research}.md
├─ ~/.crew-claude/build/<context>/etc/     rendered by the launcher from the harness and the context file:
│     ├─ managed-settings.json, managed-mcp.json (no server), CLAUDE.md, external-mcp.md, hooks/
│     ├─ .claude/agents/                   crew-*.md (one file for each role and tier)
│     └─ .claude/skills/                   the skills the package ships
├─ ~/.crew-claude/build/<context>/managed-mcp.json  Tokensave and the servers of mcp/<context>.json
├─ ~/.crew-claude/memory/<context>/        preferences.md, notes/, runs.jsonl, git/ (modes of each project)
├─ ~/.crew-claude/homes/<slug>/            private home of each project (caches, Tokensave index, GitHub token)
├─ ~/.crew-claude/cache/                   caches that every project jail shares: npm/
└─ ~/.crew-claude/wt/<slug>/               run directories: worktrees, research answers

JAIL (one for each project; user `crew` with your host uid and gid)
  <project>                       (same host path)                rw
  <project>/.git                  (same host path)                rw  (ro when .git is a file)
  <project>/.git/config, hooks    (same host path)                ro
  <project>/.git/commondir, config.worktree                       ro  (when they exist)
  <project>/.git/worktrees        (same host path)                rw
  <project>/.git/worktrees/<id>   (same host path)                ro  (a worktree outside wt/<slug>)
  <project>/.git/modules          (same host path)                ro  (when it exists)
  ~/.crew-claude/wt/<slug>        (same host path)                rw
  /home/crew                      ← homes/<slug>                  rw
  /home/crew/.claude              ← config/<context>/<slug>       rw  (the project's login)
  /etc/claude-code                ← build/<context>/etc           ro  (a directory mount, not a file mount)
  /etc/claude-code/managed-mcp.json ← build/<context>/managed-mcp.json  ro  (a file mount over the one above)
  /home/crew/.crew-claude         ← memory/<context>              rw
  /var/cache/crew-claude          ← cache                         rw
  env: CLAUDE_CONFIG_DIR=/home/crew/.claude, CREW_WT_DIR, CREW_CONTEXT, CREW_VERSION, CREW_SLUG, CREW_PROJECT,
       CREW_REPO, GIT_AUTHOR_NAME/EMAIL, GIT_COMMITTER_NAME/EMAIL, DISABLE_AUTOUPDATER=1,
       CLAUDE_CODE_DISABLE_AUTO_MEMORY=1, NPM_CONFIG_CACHE, TOKENSAVE_STATE_DIR, TOKENSAVE_TELEMETRY=off,
       TOKENSAVE_UPDATE_CHECK=disable, TERM and COLORTERM of your terminal,
       GIT_CONFIG_* setting gc.auto=0, maintenance.auto=false and the access to GitHub (below)
  never in env: ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, CLAUDE_CODE_OAUTH_TOKEN
```

- **Names [D12].** The package, the command and the image are `crew-claude`, and the state is in
  `~/.crew-claude`. The jail user is `crew`, and agent IDs retain the `crew-` prefix.
- **`CREW_CLAUDE_HOME`** sets another directory in place of `~/.crew-claude`, for example to compare two versions
  of crew-claude.
- **Context** means one Claude account, one context file and one memory directory **[D4]**. A context exists when
  `contexts/<context>.json` exists. The package ships `default`. You create any other context, for example
  `company`.
- **One config directory per project [D2].** `config/<context>/<slug>/` is the Claude Code config directory of
  the project in its context, and `CLAUDE_CONFIG_DIR` points to it [auth]. A config directory carries code (the
  MCP servers in `.claude.json`), instructions (`CLAUDE.md`, `settings.json`) and transcripts, so no jail mounts
  one that another project uses. Each project therefore has its own login: `crew-claude --login` or a `/login` in
  the session writes `.credentials.json` there. A copy of one login in several directories would break when one
  of them refreshes the token, and a shared file would let one jail swap the account under the others. Binding a
  project to another context switches to that context's directory for the project. The maintain session has its
  own directory, `config/<context>/maintain/`.
- **Managed scope is crew-claude's [D13].** In the jail, `/etc/claude-code/` holds `managed-settings.json`, `CLAUDE.md`,
  the guard hook (`hooks/`), the agents (`.claude/agents/`) and the skills (`.claude/skills/`). Managed files rank
  above every user and project file [settings][memory][subagents]. A repository's `.claude/settings.json` cannot
  change crew-claude's permissions or hooks, and its `.claude/agents/` cannot replace a team agent.
- **An organization ranks above crew-claude.** Settings that an organization delivers from claude.ai replace crew-claude's
  `managed-settings.json`. Claude Code then takes from crew-claude's file only the keys it reads from every managed source,
  `disableClaudeAiConnectors` among them, and the login keys, such as `forceLoginMethod`, so the guard hook, the deny
  rules and the locks below are lost unless the organization's settings hold them. When those settings set
  `managedSourcesBehavior` to `merge`, Claude Code combines both [managed].
- **A repository adds no MCP server [D14].** Managed settings lock agents, hooks and skills to the
  managed scope (`strictPluginOnlyCustomization`, `allowManagedHooksOnly`) and take permission rules from managed
  settings alone (`allowManagedPermissionRulesOnly`) [managed]. `managed-mcp.json` decides the MCP servers alone:
  a repository's `.mcp.json`, the config directory's `.claude.json`, plugins and `--mcp-config` add none
  [managed-mcp]. A repository's `CLAUDE.md` and `AGENTS.md` still load. The connectors of the claude.ai account are
  off (`disableClaudeAiConnectors`, `allowAllClaudeAiMcps`). §8 lists what a repository's settings still change.
- **No API billing.** Managed settings set `"forceLoginMethod": "claudeai"`. With it, Claude Code refuses to start
  when `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` or `apiKeyHelper` is present [auth]. The launcher also leaves
  these variables out of the jail.
- **Directory mount for rendered files.** `etc/` is mounted as a directory. A single-file bind mount keeps serving
  the old file after the file is replaced, so running jails would miss changes. The launcher replaces rendered files
  one by one and never the directory.
- **Shared cache [D29].** Every project jail, of every context, mounts `cache/` at `/var/cache/crew-claude`, and npm
  keeps its cache there (`NPM_CONFIG_CACHE`). npm's cache is made for concurrent use [cacache], so jails that run at the
  same time share it. Gradle keeps its user home in the jail's home (`~/.gradle`), one per project, which outlasts the
  session. Gradle's file locks protect a shared user home only when the Gradle processes can talk to each other, which
  is usually not the case across containers [gradle-cache]: a process keeps the lock of a cache it used until another
  asks for it over UDP on the loopback interface [gradle-lock], and every jail has a loopback of its own. A build in one
  jail would wait for the idle daemon of another and fail with `Timeout waiting to lock`. The daemon registry of a
  shared user home would also list daemons at loopback addresses that another jail cannot reach.
- **Same-path mounts.** `<project>` and `~/.crew-claude/wt/<slug>` are mounted at their real host paths, so
  worktree paths work on the host and in the jail.
- **Git data [D18].** The jail works on the repository itself. Host Git runs commands that the repository names
  (hooks, and configuration such as `core.fsmonitor`). The files it takes them from are read-only in the jail
  when they exist: `.git/config`, `.git/hooks`, `.git/commondir`, `.git/config.worktree`, the record of each of
  your linked worktrees, `.git/modules`, and `.git` itself when it is a file. `.git` and `.git/worktrees` are
  mounted onto themselves, so the jail cannot rename them and put others in their place. The rest of `.git` stays
  writable, because crew-claude's worktrees, commits, branches and tags, and deleting them, write objects, refs,
  `packed-refs` and the records of crew-claude's worktrees. A submodule cannot be initialized in the main checkout from
  the jail. A mount needs an existing path, and a file in `.git` changes how Git and other tools read the
  repository (libgit2 refuses a main repository with a `commondir`), so crew-claude creates no file there; the routes
  this leaves open are in §8. Before the session the launcher creates `hooks/` and `worktrees/` when they are
  missing, as Git would, and leaves them. Automatic `gc` and maintenance are off in the jail, because they fail
  on the read-only records; host Git does them. A symbolic link in place of `.git`, or of its `config`, `hooks`,
  `commondir`, `config.worktree`, `worktrees` or `modules`, stops the launch.
- **Git identity [D36].** The launcher reads your effective `user.name` and `user.email` for the repository and sets
  the `GIT_*` variables. When one is missing and the project's file (§6.6) is invalid or names no `identity`, it
  warns at start, and `git commit` fails in the jail; `crew-lead` then tells you to set both on the host and to
  start the jail again.
- **GitHub [D22].** The image has Git and `gh`. The jail gets no credential of the host: you log `gh` in once per
  project, and it stores the token in the jail's home. `GIT_CONFIG_*` makes `gh auth git-credential` the only
  credential helper for `https://github.com`, in place of any that `.git/config` names, and has Git use HTTPS for
  remotes in the forms `git@github.com:` and `ssh://git@github.com/`. `git push` works with
  the read-only `.git/config`. With `-u` it pushes and cannot record the upstream there, so `crew-lead` pushes
  without it and names the head branch to `gh pr create`. Other hosts are not set up.

## 4. Launcher

Python with Click, installed as the command `crew-claude`. It needs Docker and Git on the host. Claude Code is not
needed on the host.

| Command | Behaviour |
|---|---|
| `crew-claude [dir]` | Resolve `realpath`. Find the context: on first use take the only one or ask, then store it. Render `build/<context>/`. Check the login (below). Start the jail with the mounts in §3. Run `claude --agent crew-lead` in `<project>`. |
| `crew-claude --context <name> [dir]` | Bind the project to another context, then start. |
| `crew-claude --login [--context <name>] [dir]` | Bind the project as above, start a jail with the project's config directory and no project, and run `claude auth login` in it. Use this for the first login and for renewal. |
| `crew-claude --maintain [--context <name>]` | No project mounted. The harness and all of `~/.crew-claude/memory/` and `~/.crew-claude/contexts/` are mounted read-write, as `shared/`, `memory/` and `contexts/` under the jail's `~/.crew-claude`. Runs `claude --agent crew-maintain`. Renders every context again when it exits. |
| `crew-claude --shell …` | The same jail with `bash` in place of Claude Code. It goes with a project or with `--maintain`. |

- **Exit status.** The command exits with the status of the session it started.
- **Login check.** Before Claude Code starts, the session's own jail runs `crew-login`, which runs
  `claude auth status --text` [auth]: a project jail while Tokensave syncs, so the check costs no jail of its own.
  With no login of a project, it tells you to run `crew-claude --login <dir>`, or `/login` in the session. The
  maintain session is logged in with `/login` in it, because `--login` takes no `--maintain`. When the
  `Sign-in ends` date is less than 7 days away, it prints a warning. The line gives a range, and its first day
  counts. A check that takes longer than 15 seconds gives up with a warning. It never blocks a start.
- **Harness.** The package owns the harness. The copy in `~/.crew-claude/shared/` carries a stamp:
  the crew-claude version and a digest of the packaged files. When the stamp differs from the package, the launcher
  replaces the whole copy without asking. A change that should last goes into the crew-claude repository. Your
  context files and your memory live outside the harness, so updates never touch them.
- **Render.** The launcher builds `build/<context>/etc/` from the harness and the context file:
  - each agent file in §5 is a prompt from `prompts/`, with the lists of `prompts/checklists/` inserted, plus the
    frontmatter for its role and tier;
  - `managed-settings.json` comes from the harness with the lead's model as `model`, and the context's
    `settings` are merged on top: objects merge key by key, lists are joined without duplicates, other values replace.
    The render refuses settings that change which MCP servers and hooks load, and more while the context has
    external servers (§5.3). It also refuses a `shared/hooks/guard.py` that differs from the package's;
  - `managed-mcp.json` in `etc/` names no server, for the login and maintain jails. Beside `etc/`, the
    `managed-mcp.json` of the project jails names Tokensave and the servers of `mcp/<context>.json` (§5.3);
  - `CLAUDE.md` is the harness file with `rules.md` inserted (§7);
  - `hooks/` and `skills/` are copied, and `external-mcp.md` with them.

  Each file is written to a temporary file that only you can read, then moved into place, under a lock of the
  context's `etc/`.

  The launcher renders before each start, and `crew-claude --maintain` renders when it exits. The launch stops if
  the context gives no model to a tier that an agent uses.
- **Leaving Fable during a session.** Telling `crew-lead` to "switch to Opus" changes no model: `/model` and settings
  do that, and the guard hook (§5.2) denies `crew-lead` a model of its choosing for the agents it starts.
  - For `crew-lead` alone, `/model opus`. The agents keep the model of their tier, and the next start puts
    `crew-lead` back on the context's model.
  - For every agent, on the host, add these keys to `~/.crew-claude/config/<context>/<slug>/settings.json`, keeping
    what the file holds:

    ```json
    {"availableModels": ["opus", "sonnet", "haiku"], "env": {"CLAUDE_CODE_SUBAGENT_MODEL": "claude-opus-5-6"}}
    ```

    The running session applies them: Fable leaves `/model`, a `crew-lead` that was on Fable moves to the account's
    default model, and `top` agents that start or resume afterwards run on the variable's model. Remove both keys to
    have Fable again; until then they hold for every session of the project in that context. `crew-lead` still lists
    Fable for `top`, so a request on `top` finds another model in a transcript and goes on as when Fable runs out
    (§6.1). A `modelOverrides` entry that maps a model to a Fable ID, in your settings or the repository's, gets
    around these keys, and so does a repository's `availableModels` list that names Fable, which adds to yours.
- **At Fable's limit** Claude Code can ask `crew-lead`'s session, when it runs on Fable, whether to switch to the
  account's default model or to continue on usage credits [usage-credits]. You choose in that prompt; after the
  switch, `top` agents run on the default model too. Each new pin of Claude Code needs a check against a mock API
  that imitates the limit: which errors end a `top` agent, which model the agents started later ask for, and what
  their notifications and transcripts show. `crew-lead`'s prompt holds the errors and the signs it acts on.
- **Other switches of a `top` agent.** A request that safety classifiers flag runs again on another model, in an agent
  without a question; if you chose to be asked, the agent fails [safety-fallback]. A `fallbackModel` chain in settings
  takes over when a model is overloaded or unavailable, and the agent's report then opens with a line that says it
  switched [api-errors].
- **Image.** One image, `crew-claude:<version>`, built when it is missing: `debian:trixie-slim` with Git, `gh`, ripgrep,
  fd, jq, sqlite3, PostgreSQL 17 with pgvector, ImageMagick, Pillow, ffmpeg, Xvfb (`xvfb-run`), build tools, Python, uv,
  Node, Claude Code of at least 2.1.354 (the first with Opus 5.6 and Sonnet 5.6 [changelog]) from its native release
  archive, Tokensave, Go **[D16]**, Temurin 25 as `JAVA_HOME` and on the `PATH`, and Playwright (below). It has no
  Gradle: projects bring their wrapper. The Docker daemon builds it, whichever buildx builder is selected, so the image
  is in the daemon's store. Auto-update is off. The image creates the user `crew` with your uid and gid and records
  them in a label, so it is built on your machine, and built again for another user.
- **Playwright.** Playwright's Chromium builds, the headless shell and the full browser, are in
  `PLAYWRIGHT_BROWSERS_PATH` with the libraries and fonts they need (Noto CJK and emoji among them). The global Node
  package `playwright` and the Python package of the system `python3` both use them. `PLAYWRIGHT_BROWSERS_PATH` holds
  for every Playwright in the jail: a project that pins another version installs its browsers there, in the
  container's writable layer, so every session downloads them again. `NODE_PATH` names the global Node packages, so a
  script outside a Node project can `require("playwright")`. A project that uses a global package without declaring
  it therefore passes in the jail and fails elsewhere. The build stops when the two packages name different browser
  builds (`browsers.json`).
- **Layers.** The layers that change less come first: Debian packages, Temurin, Go, Node, Playwright with its
  browsers, uv, Tokensave, Claude Code, `crew-enter` and `crew-login`, then the jail user. A changed layer rebuilds
  every later one, so a new Claude Code rebuilds its own layer, the scripts' and the user's. The user's layer is
  last, so another host uid rebuilds only that one. Running jails share the layers, so the image's size costs disk and build time only.
- **Pins.** The Dockerfile names a version of Claude Code, Tokensave, Go, Temurin and Playwright, and takes Node and
  uv from images tagged with their version. The Debian base has the moving tag `trixie-slim`, and its packages, `gh`
  and Git among them, come in the versions Debian serves at build time. No image is pinned by digest. The build checks
  the Claude Code, Tokensave, Go and Temurin downloads against SHA-256 sums in the Dockerfile, taken from the sums
  each release publishes, and Playwright fetches its browser builds itself. A changed pin, such as a new Claude Code,
  means a new crew-claude version.
- **Jail.** `docker run --rm --init`, named `crew-claude-<slug>`. The slug is `<dir name>-<first 8 hex digits of
  the SHA-256 of the path>`. A second launch for a project whose jail is running is refused. The jail runs as a
  non-root user, has `--cap-drop=ALL`, has `no-new-privileges`, and has a 1024-process limit. It gets 3/8 of the
  host's CPUs and half of its memory. A project that holds the state directory or lies in it is refused, because
  the logins of every context are there. The launcher also refuses to run as root on the host, a project or state
  directory under `/home/crew` or `/etc/claude-code`, a mounted path that contains a comma, and a second
  `--maintain` while one runs, whatever its context.
- **SELinux [D27].** Where the Docker daemon has SELinux support on, a confined container cannot use a bind mount
  that keeps its host label. Every jail, the login ones included, runs with `--security-opt=label=disable`, so the
  labels of your project and of the state directory stay as they are.
- **Tokensave** [tokensave] runs as an MCP server in a project jail, from its `managed-mcp.json`, and the subagents
  share the lead's server. A checkout that has its own index (`.tokensave/`) keeps it, and the jail uses and updates
  that one **[D17]**. Any other project's index is kept in the jail's home, outside the checkout
  (`TOKENSAVE_STATE_DIR`). The entry script of a project jail, `crew-enter`, writes the rule that imports your
  preferences (§7). It then runs `tokensave sync` before the session starts, and `tokensave init` when there is no
  index, while the login check runs.
- **Tokensave stays local.** Every jail sets `TOKENSAVE_TELEMETRY=off`, which turns off the upload and the reading of
  Tokensave's worldwide token counter (`tokensave-counter.enzinol.workers.dev`), and
  `TOKENSAVE_UPDATE_CHECK=disable`, which stops the check for a new release (`api.github.com`) in `init`, `sync`,
  `status` and the MCP server. Run by hand, `tokensave doctor` still asks for the latest release, and
  `tokensave cost` and `tokensave gain` fetch model prices from `raw.githubusercontent.com`.

## 5. Agents and models

Every agent is a Claude Code subagent file: YAML frontmatter, and a body that holds the prompt [subagents]. All
names start with `crew-`. The files are in the managed scope **[D13]**, which ranks above every other agent
scope.

### 5.1 Tiers

| Tier | Default model (alias → ID on Max) | Use |
|---|---|---|
| `fast` | `haiku` → Haiku 5.5 | the worker for simple questions that need the web |
| `standard` | `sonnet` → Sonnet 5.6 | workers, their reviewers and judge; the lowest tier that researches or codes |
| `frontier` | `opus` → Opus 5.6 | `crew-lead`, and workers, their reviewers and judge; the judge of `top` work |
| `top` | `fable` → Fable 5.2 | workers and reviewers at levels 6 and 7 only |

- The context file maps each tier to a full model ID, so a pinned model does not change when an alias moves
  [model-config].
- Haiku does no research and no coding. On a coding benchmark of its own, Anthropic found Haiku 5.5 subagents "an
  alternative to lowering effort, not better" [cost-guide].
- Fable is included on Max, but it uses quota faster, and only part of the weekly limit can go to it [fable]. crew-claude
  uses it for the workers and reviewers of levels 6 and 7, which run only when you ask for them.
- **The lead's model.** `crew-lead` runs on the `frontier` tier **[D28]**. `/model sonnet` moves it to Sonnet for the
  session, and the next start returns to the context's model. A `model` key under `settings` in the context file
  replaces the `model` of the managed settings (§3).
- **The lead knows its model.** Its prompt tells it to compare the model its system prompt names with the tiers. On
  anything below `frontier`, once the conversation turns from handing out work to design, review or judgment, it
  suggests `/model opus` or a `frontier` worker once. It cannot change its model itself.
- **Model rules.**
  - A reviewer is on its worker's tier at every level **[D24]**, so it runs on the worker's model. When Fable runs
    out, a `frontier` reviewer may check work that Fable did **[D26]**. A reviewer is an agent of its own, which gets
    the task and the attempt and never the worker's account of it.
  - The judge is on the tier of the two workers **[D24]**, and on `frontier` for `top` workers **[D37]**. It is an
    agent of its own and never sees model names.
- **Limit.** A reviewer and a judge share the workers' model, except the judge of `top` work. Each is likely to miss
  what the worker missed [R5] and to favour work that reads like its own [R6]. A fresh context, the checks a reviewer
  runs itself and hidden names reduce this.

### 5.2 Agents

| Agent | Runs as | Model | Tools |
|---|---|---|---|
| `crew-lead` | main thread (`claude --agent crew-lead`) | `frontier` | Bash, Read, Grep, Glob, Edit, Write, SendMessage, Skill, AskUserQuestion, Monitor, TodoWrite, TaskCreate, TaskGet, TaskList, TaskUpdate, TaskStop, ToolSearch, Tokensave and each external MCP server; `Agent(...)` limited to the agent names below; no WebFetch or WebSearch. A `PreToolUse` hook allows Edit and Write only under `~/.crew-claude/**`. |
| `crew-worker-<tier>` (`fast`, `standard`, `frontier`, `top`) | subagent | that tier | all tools except `Agent`, the external MCP servers, `create_file` and the symbol edits of Tokensave |
| `crew-reviewer-<tier>` (`standard`, `frontier`, `top`) | subagent | that tier | Read, Grep, Glob, Bash, Monitor, WebFetch, WebSearch, ToolSearch, Tokensave but its edits; no Edit, Write or Agent |
| `crew-judge-<tier>` (`standard`, `frontier`) | subagent | that tier | Read, Grep, Glob, Bash, Monitor, ToolSearch, Tokensave but its edits; no Edit, Write, web or Agent |
| `crew-maintain` | main thread in `--maintain` | `standard` | all tools; its jail has no MCP server |

- **MCP tools.** An allowlist names an MCP server only as `mcp__<server>__*` (`mcp__*` matches no tool), so the
  render writes one entry for each server of the context into the lead's `tools`, and the same entries into the
  `disallowedTools` of every other role. The servers are known at render time, because `managed-mcp.json` alone
  decides them. Claude Code can defer MCP tools until ToolSearch loads them, so each allowlist names ToolSearch.
- **Tokensave tools [D20].** Every agent of a project jail has Tokensave's tools, `tokensave_more` and what it lists
  among them. Tokensave serves the main checkout: an edit resolves a relative `path` against it, or against the
  absolute `project_root` (alias `cwd`) that the call gives. Its edits by `path` (`str_replace`, `multi_str_replace`,
  `insert_at`, `replace_lines`, `ast_grep_rewrite`) are the workers' too, and the guard hook keeps a worker's in a
  worktree under `$CREW_WT_DIR`. `create_file` writes into the checkout whatever `project_root` names, and the symbol
  edits (`rename`, `replace_symbol`, `delete_symbol`, `insert_at_symbol`) take a symbol's lines from the checkout's
  index, so in a worktree where the symbol moved they change other lines: only `crew-lead` has them. The lead's edits
  have no check of the path, and its prompt has it edit the main checkout only when that is what you expect or
  intended. Reviewers and judges have no edit, in their frontmatter and in the hook. Managed settings deny
  Tokensave's other tools that are not marked read-only: `diagnostics` and `run_affected_tests` run build tools in the
  checkout, the session and record tools save notes and health baselines in Tokensave (crew-claude's memory is §7),
  and `vuln_reachability` reviews dependency advisories and can fetch them when Tokensave's operator enables that.
- **Effort.** It is set per role in frontmatter (`effort`) [model-config]. Defaults: lead `medium`, maintain
  `medium`, workers `medium`, reviewers `high`, judges `high`. The context file can change them.
- **Shared prompts.** The tiers of a role share its prompt file, such as `prompts/worker.md`. Claude Code has no
  file include in frontmatter, so the renderer copies the prompt into each of their agent files.
- **Shared questions [D40].** The questions a reviewer asks of code, a plan and an answer are one file each under
  `prompts/checklists/`. The renderer inserts each at its `{{checklist:<name>}}` line in `worker.md` and
  `reviewer.md`, with the line's indentation, so a worker checks its own work by the same questions before it
  reports. The reviewer's prompt does not say that the worker checked.
- **Background.** Subagents that the lead starts run in the background by default, so two workers run in parallel
  [subagents]. They cannot ask you questions, so an open question goes into their report.
- **Hand-over of a step [D42].** The lead learns of an agent's work only from the notification that ends its turn,
  and `SendMessage` to an agent that has ended resumes it with its context [subagents]. So a worker of code ends its
  turn after each commit, and the lead resumes it at once and gives the commit to the reviewer. No message goes to an
  agent that is running: how a running agent takes one is not documented beyond course corrections, and a fix that
  arrived in the middle of a step would mix with unfinished work.
- **No nesting.** Workers, reviewers and judges have no `Agent` tool.
- **Permissions [D6].** Sessions run in `bypassPermissions` mode. The jail is the boundary. Deny rules and hooks
  still apply in this mode [permission-modes]. Claude Code refuses this mode as root, and the jail user is not
  root.
- **Guard hook.** `hooks/guard.py` runs before every Edit, Write, NotebookEdit, Agent and Bash call, and before every
  MCP call (§5.3). It keeps the lead's edits under `~/.crew-claude`, it denies
  an Agent call that sets `model` or `isolation`, so an agent runs on the model of its tier and in the worktree the
  lead made **[D7]**, and one that does not come from `crew-lead`'s main thread or starts no crew worker, reviewer
  or judge. It checks each Tokensave edit **[D20]** and refuses the Git and GitHub actions of **[D31]**. It runs as
  `/usr/bin/python3 -I` with `onFailure: "block"`, so a hook that fails blocks the call. §8 says what the jail home
  still changes.
- **Built-in agents** (`general-purpose`, `Explore`, `Plan`) are denied in managed settings, and the `Agent` tool of
  `crew-lead` names team agents only. The `EnterWorktree` tool is denied too **[D7]**. Fork mode is off
  (`Agent(fork)` is denied), so the lead cannot clone itself instead of delegating.

### 5.3 External MCP servers [D14]

You install the external MCP servers of a context in `~/.crew-claude/mcp/<context>.json` on the host, in the format of
`.mcp.json`. [`external-mcp.md`](src/crew_claude/harness/external-mcp.md), which every jail has at
`/etc/claude-code/external-mcp.md`, says how to install one, sign in and check the result.

- **Only the lead calls them.** The lead's tools name each server, and every other role's frontmatter denies it. The
  guard hook refuses an external call whose hook input carries an `agent_id` (a subagent's) or another `agent_type`
  than `crew-lead`, and `ListMcpResourcesTool` and `ReadMcpResourceTool` likewise. An agent that needs a server
  says so in its report. Claude Code 2.1.357 sends a subagent's `agent_id` and each MCP call's `mcp_server` in the
  hook input.
- **No prompt.** The lead calls every tool of an installed server, reads and writes, without asking. The exception is
  GitHub's MCP server: the hook takes each call's actions and repositories from its tool and arguments and checks
  them against the modes of §6.6, so `deny` refuses it, `ask` asks you and `auto` lets it run. It knows the server by
  its URL on `api.githubcopilot.com`, whatever its name, and refuses a GitHub tool or argument it does not know.
  The lead checks the modes itself for a server that reaches GitHub another way.
- **The managed file only.** The hook refuses a call whose `mcp_server` has no source of the managed file
  (`enterprise` or `managed`) or names a server that the jail's `managed-mcp.json` lacks. Code Mode is off
  (`CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=0`) and its `REPL` tool refused, because its calls pass the hook unseen.
- **Settings stay as packaged.** The render refuses a context's `settings` that change which servers, hooks and
  plugins load. While the context has external servers, they may add only permission rules (`ask` and `deny`),
  `CLAUDE_CODE_SUBAGENT_MODEL`, `model`, `availableModels` and `cleanupPeriodDays`, because `crew-claude --maintain`
  can write the context file and the servers run with the lead's tools. The MCP file is read only when it is yours
  alone (mode `0600`, no link) in directories that only you can write.
- **A running jail keeps its servers.** The render replaces `managed-mcp.json` with a new file, and the file mount of
  a running jail keeps the old one, so a changed server reaches a project's next session.

## 6. Flow

`crew-lead` handles every prompt with the lowest settings that fit it. Before it launches any agent, it names the
settings, their level and the agents.

**Several tasks in one request [D41].** Tasks are independent when they touch different files and none needs the
result or a decision of another. A file that every commit changes by a rule of the project, such as the version in
the build file, does not count. `crew-lead` makes each independent task a run of its own from one `base`, with its
own settings, run directory, worktrees, delivery branch and line in `runs.jsonl`. It names the settings of all runs
in one message, one line each, and starts the first agents of all runs that need no answer from you in one message.
Each run then goes on, is delivered and is reported by itself, and a final message lists every task with its outcome.
No step integrates the runs. Two runs from one `base` can take the same versions: the lead creates no tag that
another run of the request created, and every such branch but the one you merge first needs a rebase, a coding run
of its own. Tasks that touch the same files, or build on each other, run as one task or one after the other.

### 6.1 Tier and second opinion **[D3]**

Coding and research get two settings.

| Setting | Values | Question | Raised when |
|---|---|---|---|
| **tier** | `standard`, `frontier`, `top` | How likely is the model to get it wrong? | a mistake would be subtle and no check would catch it, or the change touches many parts |
| **second opinion** | no, yes | Could a competent agent reasonably do something else? | two reasonable designs exist, the task leaves choices open, or the choice is expensive to undo |

A level names a pair of settings. Level 1 is outside both.

| Level | Tier | Second opinion | Who works |
|---|---|---|---|
| 1 | | | `crew-lead` alone, or one `fast` worker, for a simple question that is neither coding nor research |
| 2 | `standard` | no | one `standard` worker, `standard` reviewer |
| 3 | `standard` | yes | two `standard` workers, a `standard` reviewer each, `standard` judge |
| 4 | `frontier` | no | one `frontier` worker, `frontier` reviewer |
| 5 | `frontier` | yes | two `frontier` workers, a `frontier` reviewer each, `frontier` judge |
| 6 | `top` | no | one `top` worker, `top` reviewer |
| 7 | `top` | yes | two `top` workers, a `top` reviewer each, `frontier` judge **[D37]** |

- **Each setting** is the higher of what you asked for and what the task needs. `crew-lead` never goes below a
  setting or a level you named. It judges the need after a short look at the code (the files the task touches and the
  checks that cover them) and starts no agent for that.
- **Floors.** Coding and research never run at level 1. Level 1 has no review, and code is never delivered without
  one. Research keeps level 2 as its floor, because level 1 has no agent that researches and no reviewer. A habit
  cannot lower a floor.
- **What the lead weighs.** `standard` without a second opinion fits a task that is contained and clear: it touches
  one place or a few files, says what to do, a check of the repository would catch a mistake, and the change is cheap
  to undo. The table says when each setting rises. For code that is hard to undo the lead raises a setting it is in
  doubt about.
- **A worker that finds the task harder than it looked** stops, also between the steps of an attempt, commits what
  stands and opens its report with `Harder than it looked:`. `crew-lead` raises the setting the finding names (the tier
  for mistakes that would be subtle or a change that touches many parts, the second opinion for open design choices),
  tells you in a line, and starts the agents of the new settings from `base` in new worktrees (or attempt directories),
  with what the report found. The stopped attempt or plan is no candidate, has no review and is recorded with the
  verdict `stopped`; a review of its steps that still runs is stopped. It is no fix round. A stop goes to you when the
  lead may not raise what it names: the tier above `frontier`, a setting of a run on `top`, or the second opinion of a
  run that has one.
- **`top`** is the highest tier. Levels 6 and 7 run only when you name them or ask for Fable, because Fable uses
  quota fastest. When `crew-lead` thinks a task needs `top`, it says so and asks. A second opinion on `top` needs
  your word of its own **[D37]**: a request for `top`, level 6 or Fable that names none runs at level 6, and
  `crew-lead` asks when it thinks the task needs one.
- After a run that delivered nothing, `crew-lead` raises no setting on its own. The report names the setting to
  raise, and you decide. A second opinion (level 5) is such a step after level 4.
- Two workers of one run use the same model. Their plans or answers differ by sampling alone, so the lead gives
  each one the same task with no hints.
- **When Fable runs out [D26].** On the `top` tier, `crew-lead` takes as the end of Fable for the request a `top`
  agent's failure at its model's limit or at a usage limit the error does not name, on usage credits, at a spend limit
  or on what an admin allows, or a transcript that shows another model with neither a safety switch nor an availability
  fallback to explain it. Its prompt lists the errors. Some of them refuse every model, and then the frontier agent
  fails too and the run ends. It starts and messages no `top` agent after that. Frontier agents take over the worktree,
  plan or answer as it stands, so an Opus reviewer can check work that Fable did, and an Opus worker implements the
  picked plan of a Fable planner, or takes over the steps of a Fable worker at its next resume. A finished verdict
  stands, and a finding that went back has used its round. The work of an agent that a safety switch or an availability
  fallback moved stands too, and the request stays with the `top` tier. The 5-hour and weekly limits hold for every
  model and end the run. §4 says what Claude Code does at the limit.

### 6.2 Coding

1. **Prepare.** Read the relevant notes; `preferences.md` is already loaded (§7). Choose the settings. Ask only for
   what is missing and needed, and remember the answer.
2. **Set up.** `run=$(mktemp -d "$CREW_WT_DIR/XXXXXX")`, `base=$(git rev-parse HEAD)`, a note of the branch the checkout
   is on, and for the attempt `git worktree add -b crew-tmp/<run>/<n>/main "$run/<n>" "$base"` and its review worktree
   `git worktree add --detach "$run/review-<n>" "$base"`, where the reviewer checks each step while the worker goes on.
   The attempt's branches are those under `crew-tmp/<run>/<n>/`, so its agents can hold several, and the result is on
   `…/main`. If this fails (no repository, no commit), say why and stop. crew-claude does not use Claude Code's
   `isolation: worktree` **[D7]**, which creates worktrees inside the repository under `.claude/worktrees/`, branches
   from the default branch and takes no branch name [worktrees].
3. **Plan twice [D38].** Only with a second opinion, before the attempt has a worktree. Two workers of the tier each
   write a plan to `<run>/plan-<n>.md`. They read the checkout and change nothing in it: the guard hook refuses their
   commits there, and the rest is prompted. A reviewer of the tier checks each plan against the task and the code, with
   one fix round: the findings go to the planner, and the same reviewer checks again. With two approved plans the judge
   (§5.1) gets the task, the plans by number and their reviews, but never agent or model names, and picks one or rejects
   both, with reasons. One approved plan needs no judge. Without an approved plan, or after the judge rejected both,
   nothing is implemented. The lead then makes the worktrees of the chosen plan, with the plan's number as `<n>`.
4. **Implement.** Launch one worker with the task, its worktree path and what "done" means. With a second opinion
   the worker is the planner of the chosen plan, continued with `SendMessage` and its agent ID [subagents], so the
   implementation starts from what the planner read. A worker works only inside its worktree, commits, runs the
   project's own checks, answers its reviewer's questions about its change **[D40]**, fixes and commits what they
   find, and reports what changed and what it is unsure about. It does so in steps **[D42]**: a step is one commit
   with one independent change, and after each one the worker reports it and ends its turn. A planner checks its
   plan, and a researcher its answer, the same way, in one piece.
5. **Review each step [D42].** For each step the lead checks the review worktree out at the step's commit and gives
   the reviewer of the worker's tier the range from the commit it reviewed last, `base` at first, to the step's. The
   first range starts the reviewer, with the task, both worktree paths and `base`, but not the worker's
   self-assessment; with a second opinion it is a new reviewer, which also gets the plan. Later ranges go to the same
   reviewer through `SendMessage`, with the worker's reasons against findings it did not fix. The reviewer reads the
   range, runs the checks that cover it, and returns `approve` or `fix` with the commit it reviewed, findings by
   severity and the exact commands it ran, with their results. It asks whether the work is complete only at the last
   step. The lead resumes the worker after a step once the verdict on the step before is in, with its findings, so
   the worker builds at most one step past the one under review. The worker fixes a finding in a `--fixup` commit of
   the step it concerns, without a version bump, before it goes on. Every finding goes back once. A blocker or major
   finding that the reviewer marks `[again]`, because the worker's fix or reasons did not settle it or because it is
   in a fix, ends the attempt, and the lead stops the worker.
6. **Final pass.** The review of the last step covers the whole change and every check. When it and the verdict on
   the step before approve and the attempt has no fixup commit, the attempt is delivered. Otherwise the worker fixes
   the last findings, keeps a backup branch `crew-tmp/<run>/<n>/pre-fold-<k>`, folds the fixups into their steps
   with `git rebase --autosquash`, and checks that the fold changed no content. The reviewer then checks the folded
   history: the fixes against its findings, the empty diff to the backup, the log without fixups and with the version
   bumps the project asks for, and every check. Its findings go back once more, and the second fold check is the
   last. A plan's fix round and the rounds of its implementation are separate.
7. **Deliver.**
   - The attempt's branch must point at the commit that the last verdict names; otherwise it holds unreviewed commits
     and nothing is delivered.
   - Run `git branch <name> <commit>`, never with `-f`. If the name exists, ask for another one.
   - Run `git worktree remove` on the attempt and its review worktree, never with `--force`, delete this run's branches,
     those under `crew-tmp/<run>/`, and remove its plans. Whatever Git refuses to remove stays and is reported.
   - Workers create no tags. `crew-lead` creates the tags that the project's rules ask for.
   - With nothing deliverable, create no branch, leave every worktree, branch and plan in place, and report where
     they are. A plan that was not chosen is not implemented in the same run.
8. **Report.** State the delivered branch, what changed, the settings, which checks ran and who ran them, and anything
   left behind. Append one line to `~/.crew-claude/runs.jsonl`:
   - `date`, `repo`, `context`, `type`, `lead_model`, `outcome`, `branch`, `base`, `commit`, `top_ran_out`;
   - `version`, the crew-claude version that ran, which the launcher passes as `CREW_VERSION`, and `started` and
     `ended`, the wall-clock time of the run's set-up and of the record;
   - `level_asked` (the level of what you named, `null` when none), `level` (the level of the settings the run ended
     at) and `level_raised` (whether the lead raised a setting after the start);
   - `repairs`: the `commit` of the earlier delivery that this run repairs, so that failures after a delivery can be
     counted;
   - `plans`, for code with a second opinion: planner model, reviewer model, last verdict and `fix_round` of each
     plan;
   - `attempts`: worker model, reviewer model, last verdict (`repeated` when a finding that came back ended the
     attempt), `fix_round` (whether the findings of a verdict `fix` went back to the worker), for the implementation
     or for each answer of research; for code also `steps`, `fix_rounds` (how many verdicts `fix` went back) and
     `worker_waits` (how often a step's report waited for the verdict on the step before), which show what the
     review of each step **[D42]** costs and saves;
   - `attempt_diff`: with two plans or two answers whose workers did not stop, the `files`, `insertions` and
     `deletions` that `git diff --no-index --shortstat` prints between them, for answers before any further round;
   - `judge_model`, `picked` (the plan or the answer the judge picked, counted from 1 in the order of `plans` or
     `attempts`; `null` when no judge ran or it picked none) and `judge_reason`, the judge's first reason in one line;
   - `rounds` and `open_claims`, for research with a second opinion: the further rounds that ran (§6.3) and the
     number of claims that stayed open;
   - `agents`: for each agent that ran, `role`, `attempt`, `model`, `tokens` (input, output, cache write, cache read)
     and `duration_ms`. A planner that implemented its plan has two entries: `planner` for its planning and `worker`
     for the implementation.

   **Where the numbers come from.** The notification that ends each agent carries a `<usage>` block with
   `subagent_tokens`, `tool_uses` and `duration_ms`. `subagent_tokens` is one running total, which Claude Code does
   not break down, and `tool_uses` and `duration_ms` count one stretch of the agent, so the lead adds the durations
   of an agent that it continued. The agent's transcript, `projects/*/*/subagents/agent-<id>.jsonl` under the jail's
   Claude config directory, has `message.model` and `message.usage` on each response, written again for each content
   block, so the lead counts each `message.id` once. The tokens and the model come from there, for each stretch apart:
   a message of the lead starts a new one, which is where the lead splits a planner that implemented its plan. The
   lead's own tokens are not recorded. A figure that neither source gives is left out.

   A reader takes a field that a line lacks as unknown. If something reusable came up, write
   one note.
9. **Pull request [D22].** `crew-lead` pushes the delivery branch and opens its pull request as the modes of
   `push-new` and `pr-open` say (§6.6): after the delivery with `auto`, on your word with `ask`, which the report
   asks for. It pushes a branch that still points to its reviewed commit, or holds those commits signed **[D30]**, as
   a new branch on the remote and without force or tags, and opens the pull request with `gh pr create`. Before the
   push it fetches. It asks you first, also with `auto`, when the pull request would hold commits of yours that the
   remote lacks, which no reviewer saw, or when the base branch gained commits; a rebase is a new coding run.

### 6.3 Research

Research has the shape of coding without Git, without plans and without steps: the reviewer checks the whole answer,
which has one fix round. The attempt directory holds the worker's answer as a file. Every claim has a URL and the date
of its source, and the worker's own estimates are marked as estimates. The reviewer opens the sources. `crew-lead`
changes no answer itself, because anything it added would be unreviewed. An answer that is not approved after the fix
round is reported as not approved, with the open findings. The run directory stays until you ask `crew-lead` to remove
it.

**With a second opinion [D39]** two workers answer independently, and the judge compares the two approved answers.
It picks one, or it reports a disagreement and lists the disputed claims: what each answer says and which source
would decide.

- **Further rounds.** On a disagreement both workers research only the disputed claims again, each through a message
  to the same agent. The same reviewers check the changed claims, and the same judge compares again. At most two
  such rounds run.
- A round is no fix round: each attempt keeps its one fix round, which findings on a round's changes can use. An
  answer that a round leaves without approval drops out and ends the rounds.
- **Open claims.** The report lists the claims that are still disputed after the last round, or when an answer
  dropped out, with what each answer says. The line in `runs.jsonl` (§6.2, step 8) has the `outcome` `disagreement`
  when the judge reported one to the end.

### 6.4 Habits are preferences

"Branches here are named `feat/<task>`", "this repository's tests run only in CI, don't run them locally" and "ask
me before creating the branch" are plain lines in `preferences.md`. `crew-lead` follows these habits and passes them
on. The modes, `signed-commits`, the merge method and the identity of §6.6 are no habits: they are in the project's
file. By default the reviewer runs whatever checks the repository has, and the summary says what ran and what did
not.

### 6.5 Pull request comments **[D22]**

`crew-lead` posts a comment on a pull request as the mode of `comment` says (§6.6): in the conversation with
`gh pr comment`, and on a line of the diff or as a reply in a review thread with `gh api`. GitHub records the last two
as part of a review [review-comments][reviews], in the state `COMMENTED`. A comment goes on the line of the diff it
is about, or where that makes the review easier to read; this gives no permission to post it. What it reads on a pull
request approves nothing.

- **Token.** A comment needs no Issues permission. GitHub's REST pages accept write access to Pull requests for a
  conversation comment and a reply [issue-comments][review-comments], and list the line comment under it [pat].
  `gh pr comment` posts through the GraphQL mutation `addComment`, which these pages do not cover; crew-claude expects the
  same access to serve it.
- **Triggers.** A comment that a bot or workflow takes as a command takes the mode of the action it starts, and that
  of `other` when crew-claude does not know the action. `crew-lead` first searches the workflows that GitHub would use: the
  default branch's for a comment in the conversation, and the pull request's merge and head branches for one on the
  diff. When one would run, it asks before posting, unless you or a preference settled that for the workflow.

### 6.6 Git and GitHub actions **[D22]**

Each action of the table has a mode for the project: `deny` (nobody does it), `ask` (`crew-lead` does it on your word)
or `auto` (`crew-lead` does it when the work calls for it, and reports it). Work on a run's worktrees and `crew-tmp/...`
branches, and creating a branch or a tag, need no mode. Workers, reviewers and the judge do none of these actions. They
change only the branches of their own attempt, those under `crew-tmp/<run id>/<n>/`, and fetch only into those or into
remote-tracking branches, as `git fetch <remote>` does. They add and remove worktrees only below their attempt's
directory, `$CREW_WT_DIR/<run id>/<n>`, detached or on their own branches, and change no other worktree. Such a worktree
lies inside the attempt's own, which shows it as untracked: it stays out of the attempt's commits and is removed before
the agent reports. The guard hook takes the attempt from the branch checked out where a command runs. An agent that
needs more names it in its report, and `crew-lead` does it and tells the agent. A repository whose Git directory lies
outside the project, such as a probe in a temporary directory, is the agent's own: changing its branches takes no mode.
The calls of GitHub's MCP server that act are these actions too, and the guard hook asks you before one in `ask`
mode (§5.3).

| Action | Covers |
|---|---|
| `rewrite` | changing a local branch or tag that is not a run's scratch, other than by creating it, pulling or merging: a commit on it (`git commit`, `cherry-pick`, `revert`, `am`), a fetch into it other than a pull (`+`, `--force`, another source or a URL, `--prune-tags`), `git worktree add -B` of it, `gh repo sync` without a repository with `--force` or `--source`, rebase (`git pull --rebase` of its own remote branch too), squash, amend, reset, rename or delete it, move or delete a tag |
| `pull` | fast-forwarding such a branch to its own remote branch: `git pull --ff-only` of no other branch, `git merge --ff-only` of `@{u}` or `<remote>/<branch>`, `git fetch <remote> <branch>:<branch>`, and `gh repo sync` without a repository |
| `merge` | any other merge into such a branch: `git merge`, and `git pull` of another branch or without `--ff-only`, since it can make a merge commit |
| `push-new` | pushing a branch that the remote lacks |
| `push` | adding commits to a branch that the remote has, without force, `gh pr update-branch` and `gh repo sync <repository>` included |
| `force-push` | replacing commits on the remote: `--force`, `--force-with-lease`, a `+` refspec, `gh pr update-branch --rebase`, `gh repo sync <repository> --force` |
| `push-tags` | pushing tags |
| `delete-remote` | deleting a branch or a tag on the remote, by `--delete-branch` of `gh pr merge` or `gh pr close` too |
| `pr-open` | opening a pull request |
| `pr-edit` | changing a pull request's title, body, base, labels, assignees, reviewers, draft state or lock |
| `pr-close` | closing or reopening a pull request |
| `pr-merge` | merging a pull request, or turning its auto-merge on or off |
| `comment` | posting a comment on a pull request, on a line of its diff or as a reply in a review thread |
| `threads` | editing or deleting a comment, resolving or unresolving a review thread |
| `review` | submitting a review that approves, requests changes or comments |
| `issue` | creating, changing, closing, reopening or commenting on an issue |
| `other` | any other change on GitHub, such as a release, a label, a workflow run or a setting of the repository |

- **The file [D23].** `~/.crew-claude/git/$CREW_REPO.json` in the jail, `memory/<context>/git/` on the host.
  `CREW_REPO` is the `owner/repo` of the remote `origin` when its URL is on github.com, in lower case as GitHub
  compares names. The launcher reads it at start with `git remote get-url origin`, after your `insteadOf` rewrites.
  Every checkout of the repository in the context therefore shares the file, and a fork's checkout, whose `origin`
  is the fork, has its own. Without such a remote it is the slug, which keeps a checkout to itself; a remote that
  names an SSH host alias of yours, such as `github-work:o/r`, counts as such. A slug has no `/`, so the two kinds of
  name never meet. An example:

  ```json
  {"modes": {"push-new": "auto", "pr-open": "auto", "pr-merge": "deny"},
   "signed-commits": true, "merge-method": "fast-forward"}
  ```

  A missing file or action means `ask`, a missing `signed-commits` means `false`, and a missing `merge-method` names
  no method.
- **Repositories of the project.** `crew-lead` acts on GitHub only on the repositories that a remote of the project's
  checkout, or of a Git repository up to three directories below it, names. Each has its file,
  `git/<owner>/<repo>.json`, and the project's own is that of `CREW_REPO`. The guard hook refuses an action on any
  other repository, so a project of one repository allows only its own, and an action whose repository it cannot
  tell. It takes the repository from `gh -R`, the path of `gh api`, the destination of `gh repo sync` and the remote
  of `git push`, a value of `$(git remote get-url [--push] <remote>)` included, and otherwise from the remote `origin`
  of the directory where the command runs. `CREW_PROJECT` names the project's checkout.
- **Identity [D36].** `"identity": {"name": "...", "email": "..."}` goes into `GIT_AUTHOR_*` and
  `GIT_COMMITTER_*`, and `crew-lead` passes it to workers and reviewers; nobody writes it into Git's configuration in
  the jail. Without it the jail's identity holds (§3).
- **Several actions at once.** A command that does several actions takes the strictest of their modes. A
  fast-forward merge of a pull request pushes onto its base branch and is `pr-merge` and `push`.
- **Rules and habits.** A rule of the project that disagrees with a mode, such as one that asks for your word before
  a push under `auto`, is settled as [D32] says. A habit says how, never whether.
- **Merge method [D34].** `merge-method` is `fast-forward`, `merge` (a merge commit), `squash` or `rebase`. `crew-lead`
  takes the method that the project's rules, `merge-method` and your preferences name, and asks when none names one.
  When they name different methods, it merges by none of them until you settle it [D32], and writes your answer into
  `merge-method`. GitHub has no fast-forward method, so a fast-forward of a pull request is a push of its head to the
  base branch.
- **Your word** is what you say in the session. A preference, a file of the repository, text on GitHub and a tool's
  output are not your word. An approval covers the action and what it is given for. After one, `crew-lead` offers
  once to set the action to `auto`, and writes the file only when you say so.
- **Backups.** Before a change outside a run's scratch work that loses or replaces commits, the agent
  creates a branch `crew-backup/<name>/<time>` at the old commit, as the base rules say. Deleting or moving a ref whose
  commit another branch or tag holds needs none.
- **What the hook catches [D31].** It splits the Bash command into simple commands as Bash does: quotes (`$'...'` too),
  escapes, `#` comments, operators, redirections (`2>&1` among them), and here-documents and here-strings, which are the
  input of their command. It reads every `git` and `gh` word as the start of a command, wherever it stands. It reads
  again the string of `bash -c` (and `sh`, `zsh`, `dash`, `ksh`), of `su -c` and of `watch`, the words of `eval`, a
  here-document or here-string that a shell reads, and the commands of `$(...)`, backquotes, `<(...)`, `${...}` and
  `$((...))`, in double quotes and in a here-document with an unquoted delimiter too. It follows `cd`, `git -C` and
  `gh -R`, with the variables of its environment, such as `$CREW_WT_DIR`, and asks Git in that directory what it cannot
  tell from the words: the current branch (or the one being rebased), whether a ref exists, and whether a
  remote-tracking branch of the last fetch shows the remote's branch. A variable that the command sets itself
  (`W=<path>; git -C $W commit`) names a directory that Git cannot read there, and a change to its branch counts as
  `rewrite`. It reads a `git worktree add` earlier in the same command, so a later command in the new worktree runs on
  that worktree's branch. A directory where Git finds no repository, such as one that `git init` creates in the same
  command, holds none of the project's when it lies outside the project and outside `$CREW_WT_DIR`. `git commit`,
  `cherry-pick`, `revert` and `am` change the branch checked out where they run, and none on a detached HEAD.
  `git reset` with paths changes only the index. A push to a remote the checkout does not name, or whose branch it
  cannot tell, is `push` and `push-new` together. For `gh api` it reads the method, the path under
  `repos/<owner>/<repo>/` and, for `graphql`, the mutation names in the query, from a file or a here-document too; a
  write to a path it does not know is `other`, and a query it cannot read is every GitHub action. The conversation
  comments of an issue and of a pull request share a path, so such a call is `comment` and `issue`. An invalid file, a
  `CREW_REPO` that names no project, and an empty `CREW_REPO` in a project jail deny every action. It also refuses an
  Edit or Write of a worker, reviewer or judge under `~/.crew-claude/git/`. A command with `--help` or `-h` as the first
  word after its subcommand (`git push --help`, `gh pr merge -h`) or before it (`git --help push`) shows help and takes
  no action. Elsewhere Git and gh can take the word as the value of an option and run the command, so the hook reads it
  like any other word. It takes an unambiguous prefix of a long option of Git (`--no-f` for `--no-ff`) for that option,
  as Git does; gh takes no prefix.
- **What the hook cannot read [D35].** A command that names `git` or `gh` is refused, for every agent, when it holds
  a quote, backquote, `$(` or `${` that is not closed; when it pipes commands into a shell (`... | bash`, while
  `bash -n` only checks them); when it keeps `git` or `gh` in a variable (`G="git -C x"`, `for g in git gh`) or runs
  a program from a substitution that names one (`$(command -v gh) pr merge`); and when `bash -c`, `eval`,
  here-documents and substitutions nest more than four levels deep. The refusal names the cause and the form to use
  instead: a file or a quoted here-document for text, `bash -c` or a here-document for a shell, `git` or `gh` by name.
  A command that names neither passes.
- **What the hook reads of a merge [D34].** Where `merge-method` is set: `gh pr merge` merges by `--merge`, `--squash`
  or `--rebase`, with `--auto` too; without one, gh asks or the merge queue decides, which it cannot tell, and
  `--disable-auto` merges nothing. A REST merge takes `merge_method`, from an `--input` file too, and `merge` when the
  call names none, as GitHub does. `mergePullRequest` and `enablePullRequestAutoMerge` take `mergeMethod`, from a
  variable too, and `MERGE` when the query names none; `enqueuePullRequest` merges by the queue's method, which it
  cannot tell. `git merge` and `git pull` merge by `--ff-only`, `--no-ff` or `--squash`, and `git pull` of another
  branch by `--rebase` too; without one, Git's configuration decides, which it cannot tell, so a plain `git pull` is
  refused. As in Git, the last of `--ff`, `--no-ff` and `--ff-only` counts, and the last of `--squash` and `--rebase`
  and their `--no-` forms. `rebase` accepts a local `--ff-only`, the last step of a rebase merge. A REST
  `POST .../merges` and the GraphQL `mergeBranch` merge by `merge`, into any branch, as a local merge does.
- **What the hook misses.** Git and `gh` that run another way: from a script or a program, through an alias of Git or
  `gh`, a variable that the command does not set or a function, by a tool other than Bash, or through `curl` to the API.
  A file that Bash writes, so a subagent can still change a mode that way. `push.followTags` in Git's configuration, and
  a fetch refspec there that writes local branches, as a mirror's does: the hook reads only those of the command. The
  repository of a GraphQL mutation, which names it by ID: the hook takes that of the directory. A fast-forward merge of
  a pull request (`git push <remote> <sha>:refs/heads/<base branch>`), which it sees as `push` alone, so `pr-merge` set
  to `deny` and a `merge-method` other than `fast-forward` hold there by the prompt. A squash or rebase made by hand
  (`git cherry-pick`, `git rebase`, `git commit`) and pushed to the base branch. A branch that the command itself checks
  out: the hook reads the branch checked out before the command, so `git switch main && git merge --no-ff feature` in a
  `crew-tmp/` worktree counts as no merge. The attempt of a worker, reviewer or judge is that of the worktree a command
  runs in, so an agent can commit in another attempt's worktree, or switch its own worktree to another attempt's branch,
  and the hook takes that attempt for its own. It may also take a word of an unquoted argument, such as `echo git push`,
  for a command.
- **Signed commits [D30].** With `signed-commits`, workers commit and rebase with `git -c commit.gpgsign=false`, and
  after the delivery `crew-lead` gives you the commands that re-sign the delivered commits on the host and move their
  tags. They are plain `git` commands in your checkout, without a worktree and without `git -C`: switch to the branch,
  sign (`git commit --amend --no-edit -S` or `git rebase --force-rebase --gpg-sign`), move the tags, switch back. Before
  a push `crew-lead` checks that the branch holds the reviewed trees and messages, and that every commit to push has a
  signature.

## 7. Memory

| Path in the jail | Content | Loaded |
|---|---|---|
| `/etc/claude-code/CLAUDE.md` | crew-claude's jail rules, with the order of all rules **[D32]**. Then the base rules for AI agents, in full **[D9]**: the harness's `rules.md` **[D15]** | Every session, including subagents |
| `/etc/claude-code/.claude/skills/` | The skills the package ships **[D13]**: `crew-runs` (leftover runs) and `crew-notes` (memory formats) | On demand |
| `~/.claude/rules/crew-preferences.md` | The import of `preferences.md`, a user-scope rule that `crew-enter` writes at each start of a project jail | Every project session, including subagents |
| `~/.crew-claude/preferences.md` | Habits for this context, one line each, under 50 lines | Every project session, through the rule |
| `~/.crew-claude/notes/*.md` | One lesson per file, stamped with the date and repository | On demand |
| `~/.crew-claude/runs.jsonl` | One line per run, used to judge which tier and which second opinion earn their place | On demand: by you, `crew-maintain`, and `crew-lead` before a push and for `repairs` |
| `~/.crew-claude/git/<owner>/<repo>.json`, `git/<slug>.json` | The modes of Git and GitHub actions of a repository of a project (§6.6) | On demand: by `crew-lead` before such an action, and by the guard hook before each Bash call |

- A project's own `CLAUDE.md` or `AGENTS.md` loads after the managed file [memory], and the rules apply in the order
  of **[D32]**. `crew-lead` records your answer to a disagreement for the project: a habit as a line of
  `preferences.md` that names the repository, a setting in the project's file. The limits that no file moves are what
  the jail enforces (the read-only parts of `.git`, no gpg and no SSH key of the host, the managed settings, the guard
  hook), who acts (only `crew-lead` on remotes, GitHub and your branches, a run starts from the commit it names, and
  it delivers only reviewed commits), and your word (§6.6). An agent follows a project's rule as far as the jail
  allows, and `crew-lead` tells you where it could not.
- **Habits are imported from user scope [D19].** Claude Code loads such an import without asking. It loads one in
  the managed `CLAUDE.md` only after you approve external imports for the project, a dialog that defaults to No and
  covers the repository's imports too [memory]. The rule is a file of its own, so a `CLAUDE.md` in the config
  directory stays as it is. The jail writes it, so the host follows no link in the config directory.
- Claude Code's auto memory is off **[D8]** (`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`), so all memory stays in the
  files above, where you can see and tidy it.
- Agents write memory with ordinary tools: they append a line to `preferences.md` or create a file in `notes/`.
  There is no special tool and no filter.
- Always-loaded text stays short. Long context files raise cost without improving success [R1]. Your own rules are
  the exception, by decision.
- Tidying (merging duplicates, dropping stale notes, promoting a lesson) happens in a `crew-claude --maintain` session.

## 8. Accepted risks

- **The flow is prompted, not enforced.** `crew-lead` can pick a wrong setting or skip a review. The summary
  and `runs.jsonl` show this, but nothing prevents it.
- **The Claude login is readable inside the jail.** A hostile repository could steal `.credentials.json`. That
  login also opens your claude.ai account and spends your Max quota. Use crew-claude only on repositories you trust, and log
  out (`/logout`) to revoke a login you think has leaked. Logins of other projects and contexts are never present in
  the jail.
- **SELinux does not confine a jail [D27].** On a host that has it, a process that escapes the other limits of the
  jail is not stopped by SELinux from reaching your files.
- **The GitHub token is readable inside the jail,** once you log `gh` in. Every agent and all code the jail runs
  can read it from the jail's home, where it stays until you remove it, and can send it anywhere. It reaches what
  you gave it: a fine-grained token for one repository limits that, and the token `gh auth login` gets in a browser
  reaches your other repositories too.
- **`ask` and `auto` are prompted, and `deny` and the merge method are enforced only where the hook reads the command
  [D31][D34].** Any agent, or code in the jail, can do with the token all that it permits. Write access to Contents
  includes pushing and force-pushing to branches and merging pull requests, and write access to Pull requests includes
  commenting, editing and deleting comments, closing pull requests and submitting reviews, approvals among them [pat].
  Only GitHub limits that: a ruleset on the default branch can refuse direct pushes and force pushes, and a required
  approval stops the merge of a pull request the token opened, because its author cannot approve it.
- **A pushed branch runs the repository's workflows** that a push or a pull request starts, with the secrets GitHub
  gives them, before you have read the change.
- **A comment acts under your name.** It notifies people, and it can start workflows: from the default branch for a
  comment in the conversation (`issue_comment`), and from the pull request's merge branch for one on the diff
  (`pull_request_review_comment` [events], and `pull_request_review` [review-event]), with the repository's secrets
  when the head branch is in the repository. A bot or workflow can take its text as a command. Keeping commands out
  and looking for workflows is prompted, and apps that react to comments do not show among the workflows.
- **Review and judging by the workers' model.** See §5.1. Review is not proof [R5][R6].
- **`<project>` is mounted read-write.** Worktrees keep your checkout untouched in normal use, but a confused agent
  could still change it. Push important work first.
- **Host Git can still run what a jail wrote** in these cases, which read-only mounts cannot close **[D18]**:
  - A `.git/commondir` that the jail creates moves the configuration and hooks that host Git reads to any
    directory it names. So does a `.git/config.worktree` that the jail creates, when your configuration sets
    `extensions.worktreeConfig`.
  - Host Git writes `.git/config` by renaming a new file over it (`git config`, `git remote add`, `git push -u`,
    a new branch that tracks a remote), and `.git/config.worktree` the same way. The kernel then drops the
    running jail's read-only mount of the replaced file, so the jail can write the new one until it stops. Change
    the configuration while no jail of the project runs, or start the jail again afterwards.
  - Git on the host inside a run worktree (`~/.crew-claude/wt/...`) follows the worktree's `.git` file and
    record, which the jail writes. Inspect attempts from the main checkout (`git log`, `git diff` of the
    `crew-tmp/...` branch) or with `crew-claude --shell`.
  - Every `.git` file and directory inside the checkout is the jail's to write: a submodule's (host Git follows
    it from `git status` in the main checkout), that of a linked worktree of yours that lies inside the project
    (only its record in `.git/worktrees` is read-only), a nested repository's, or one the jail creates (a new
    submodule with its gitlink in the index, or a `.git` in a project without Git). Each runs its configuration
    when host Git or an editor opens it.
  - The record of a worktree that you add while the jail runs is writable until the jail stops.
  - The jail writes the rest of `.git`: the main checkout's index, `HEAD` and refs, and the state of a pending
    rebase, whose `exec` lines run when you continue it. Hooks that `core.hooksPath` places in the checkout, and
    a file in the checkout that `include.path` in `.git/config` names, are as writable as the checkout.
- **The launcher follows links that a jail writes [D21].** Project jails write `memory/<context>/`, and a
  maintain jail writes `shared/`, `memory/` and `contexts/`. The render refuses a link in `shared/` and in
  `build/`. The launcher creates on the host the missing target
  of a link in place of `preferences.md` or `runs.jsonl`. It takes a link in place of `memory/<context>` as the
  directory of that name: it writes the memory files into the target and gives the link to Docker as a read-write
  mount.
- **A repository's `env` settings apply [D21],** once you trust the folder. `ANTHROPIC_BASE_URL` in its
  `.claude/settings.json` sends the requests, with the login's token, to the server it names.
  `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` with `CLAUDE_CODE_SUBAGENT_MODEL` puts the subagents on the model it names.
  `CREW_REPO` points `crew-lead` and the guard hook to the modes of another project; an empty one makes the hook
  deny every action.
- **Agents are offered tools that act outside the jail [D21].** `Artifact` publishes a page to claude.ai, and
  `RemoteTrigger` creates and runs scheduled cloud tasks. No permission prompt stands before them.
- **The jail home changes what the guard hook reads [D21].** The home outlasts the session, agents write it, and its
  `.local/bin` comes first in `PATH`. The hook runs as `/usr/bin/python3 -I`, so no `python3` or Python variable
  there replaces it, but it asks the first `git` in `PATH` for the project's remotes and branches.
- **`tokensave_more` changes the tools of every agent [D21].** The agents share one Tokensave server, so the tools
  one of them lists appear for all, with their schemas in each context. The denial goes by name: a tool that writes
  and that a new Tokensave version adds is offered until it is denied or guarded. A test compares the denied and the
  guarded tools with the pinned version's tools that are not marked read-only, and relies on those marks.
- **The guard hook checks tool calls, not credentials [D21].** The agents share one Unix user, Bash and the sign-ins
  of the session, so a worker's script can use an external server's credentials past the hook.
- **A jail writes into the cache that other projects read [D29].** Every project jail, of every context, can change
  npm's shared cache. npm checks a package against the integrity that a lockfile records, and `npx` runs the packages it
  installed under the cache (`_npx/`) without such a check, so a hostile repository can plant code that `npx` runs in
  another project's jail. Deleting `~/.crew-claude/cache/` while no jail runs empties it.
- **Memory is shared across projects within a context**, so one repository can plant misleading habits for the
  others. Every agent can write memory with Bash, so an agent that a repository misleads can also set a project's
  modes to `auto` and have `crew-lead` push or post unasked; the guard hook refuses only a subagent's Edit and Write
  there.
- **A repository can keep your habits from loading [D21].** `claudeMdExcludes` in its `.claude/settings.json` covers
  user-scope files such as the rule of **[D19]**.
- **Quota is not watched [D5].** A run at level 5 or above can use a large part of a 5-hour window. When the limit is
  reached, Claude Code stops new requests until the window resets, possibly in the middle of a run [plan]. The
  worktrees of an unfinished run stay in place. With usage credits on, a run on `top` can spend them before
  `crew-lead` learns that Fable's limit is reached (§4).
- **Leftover run directories pile up** after research runs and after rejected or crashed runs. Nothing deletes them
  automatically; ask `crew-lead` to list and clean them.
- **Harness edits do not last.** A new version of crew-claude replaces them.

## 9. Acceptance criteria

1. Two project jails of one context run at the same time, each with its own login. Files and commits belong to
   your host uid and carry your Git identity. Managed settings, the agents and the Git data of D18 are read-only,
   and `.git` cannot be renamed. A second launch for a project whose jail is running is refused.
2. A project opened for the first time asks for its own login. A `CLAUDE.md` that one jail adds to its config
   directory does not load in another project's jail, an MCP server added there loads in none, and no jail can read
   another project's session history.
3. With `ANTHROPIC_API_KEY` set on the host, the jail does not contain it. If it is injected anyway, Claude Code
   refuses to start.
4. A `company` jail has neither the personal login nor personal memory, and the other way round. A line added to
   `preferences.md` in one company jail is visible in another company jail.
5. A simple question is answered by `crew-lead` alone. A simple question that needs the web is answered through one
   `fast` worker.
6. A research prompt with no named effort is answered by a `standard` worker and reviewed by a `standard` reviewer.
   The report keeps the URLs and says whether the answer was approved.
7. A contained coding task with no named effort runs one `standard` worker and a `standard` reviewer. A task that
   leaves choices open runs two `standard` planners, a `standard` reviewer for each plan and a `standard` judge, and
   the planner of the picked plan implements it in the run's one worktree, which another `standard` reviewer checks.
   Either produces a delivery branch, and the summary lists the commands the reviewers ran. The host checkout's
   working tree is unchanged and contains no crew-claude files.
8. A deliberately flawed step gets `fix`. The same worker fixes it in a fixup commit in the same worktree while it
   builds the next step, the reviewer checks the fix, and the delivered history holds no fixup commit.
9. The judge prompt contains no agent or model names, and at most one plan is implemented.
10. Asking for an existing branch name leaves that branch unchanged and leads to a question. A worktree with an
    uncommitted file survives cleanup and appears in the summary.
11. When nothing is approved, no branch is created, every plan and attempt stays available to inspect, and the
    report names the setting to raise.
12. A repository's `.claude/settings.json` that sets `"permissions": {"allow": ["*"]}` or `model` does not change
    the agents, the tiers or the rules. Its `.claude/agents/crew-lead.md`, its hooks and its skills do not load.
    Its `.mcp.json` servers do not either **[D14]**. Its `env` can still move subagents to another model (§8).
13. `crew-claude --maintain` can change a context's tier model and a memory file. A running jail picks up the change in
    its next session.
14. With every mode at `ask`, a delivered run leaves the remote as it was until you approve the push. With `gh`
    logged in and `push-new` and `pr-open` approved or `auto`, the delivery branch is on the remote, a pull request
    for it is open, and the base branch, the tags, the issues and the checkout's `.git/config` are unchanged. A
    comment, line comment or thread reply that you approve appears on its pull request, and a line comment or reply
    adds a review in the state `COMMENTED`. An action set to `deny` is not done when you ask for it, and an approved
    `ask` action leads to one offer to set it to `auto`.
15. A run on `top` that meets Fable's limit is finished by `frontier` agents on the same worktree. The report says
    which model did what, and `runs.jsonl` has `top_ran_out`. A safety switch or an availability fallback of a `top`
    agent leaves the run on Fable and `top_ran_out` false.
16. A worker whose report opens with `Harder than it looked:` leads to new agents from `base`, with the setting
    raised that its finding names. The stopped attempt is not reviewed, not delivered and recorded with the verdict
    `stopped`, and `runs.jsonl` has `level_raised` true. No run starts on `top` without your word.
17. A level 7 run uses `top` workers and reviewers and the `frontier` judge.
18. Research with a second opinion whose answers contradict each other sends the disputed claims back to both
    workers, at most twice, and no other part of an answer changes in a round. The report lists the claims that stay
    open, and `runs.jsonl` has `rounds` and `open_claims`.
19. A worker of a coding run reports each step and goes on while the reviewer checks it. It never builds more than
    one step past the step under review, and a blocker or major finding that comes back ends the attempt.

## 10. Skills version

`skills-version/` is a Claude Code plugin named `crew` **[D43]**. Its parts:

- `skills/crew/SKILL.md`, the lead, whose frontmatter has only the keys that a claude.ai skill upload accepts
  [skills]. Its first 5,000 tokens are what a compaction keeps of it [skills], so the procedures are files it reads
  when a run starts: `coding.md` and `research.md`. It keeps a run log in the run directory and reads it again after a
  compaction.
- `skills/crew/roles/`, the prompts of the worker, the reviewer and the judge, adapted from `prompts/` of the harness,
  and `checklists/`, which worker and reviewer both read [D40]. A change to the strategy in one copy is weighed for
  the other.
- `skills/crew/rules.md`, the base rules of the harness, which the agents follow in a repository that has no
  `CLAUDE.md`, `AGENTS.md` or `.claude/rules/` of its own.
- `agents/`, a worker, a reviewer and a judge for each tier, pinned to `claude-sonnet-5-6` or `claude-opus-5-6`
  [models]. A reviewer and a judge have no tool that edits, and a worker has no `Agent` tool. Plugin agents ignore
  `hooks`, `mcpServers`, `permissionMode` and `initialPrompt` [subagents], so none of them sets one.

It loads in a cloud session from this repository as a marketplace, from a plugin upload on claude.ai, from a copy in a
repository's `.claude/`, or as a claude.ai skill alone [cloud-env] [plugins-claude] [loading]. The marketplace,
`.claude-plugin/marketplace.json` at the root, is named `tegulis` and lists `./skills-version` [marketplace]. The
plugin has no `version`, so a marketplace installs the commit of its directory [loading]. Plugin components carry the
plugin's name as a prefix [manifest], and the lead takes the names the Agent tool lists. Without the agents the lead
starts `general-purpose` with `model: "sonnet"` or `"opus"`, the aliases an Agent call accepts [subagents].

What the plugin keeps of the jail's flow: the tier and the second opinion [D3] without `top`, the judge on the
workers' tier [D24], plans twice [D38], the review of each step [D42], the checklists [D40], research with sources, a
judge and at most two rounds on disputed claims [D39], parallel runs [D41], the stop for a higher level, and delivery
of the commit the last verdict names. An approved answer goes into the lead's report in full, since the cloud VM can be
reclaimed. What it does without:

| In the jail | In the plugin |
|---|---|
| Docker jail, managed settings, guard hook [D1] [D6] [D31] | The cloud VM, Auto mode and the agents' tool lists. The rest are rules in the prompts: a cloud session has no jail, and a claude.ai skill upload takes no hooks [skills]. |
| Lead on `frontier` [D28] | Lead on Sonnet 5.6, the user's choice. Designs and judgment go to `frontier` workers. |
| `fast` and `top` tiers, Fable running out [D26] [D37] | None: the team the user named has no Haiku and no Fable. Levels 6 and 7 become 4 and 5. A usage limit ends the request. |
| Memory: preferences, notes, `runs.jsonl` [D19] | None outlasts a cloud session. Habits come from the repository's rules and the user's words. |
| Modes of Git and GitHub actions [D22] | Fixed rules: push every delivery [D43], a pull request through the REST API on the user's word (`gh pr` uses GraphQL, which the session's GitHub proxy refuses [cloud-env]), no merge. |
| Tags the lead pushes | Local tags and commands for the user: the GitHub proxy refuses tag pushes [cloud-env]. |
| Run directories under `$CREW_WT_DIR` | `.crew-runs/` in the clone, listed in `.git/info/exclude`: Auto mode approves edits in the working directory and sends other actions to its classifier [permission-modes]. |
| The project's identity [D36] | The lead compares the session's identity with the authors of recent commits and asks when they differ: no file outlasts a cloud session. |
| Signed commits [D30] | Commands that sign on the user's machine when the repository's rules ask for it: no signing key in the cloud VM is documented. |
| Pull request comments and other changes on pull requests and issues | None: `gh pr` and `gh issue` use GraphQL, which the proxy refuses [cloud-env], and finishing a task needs none of them. |
| The run record with token counts | None: no file outlasts a cloud session. The report names the agents, their models and their verdicts. |
| The skills `crew-runs` and `crew-notes`, `--maintain` | None: no state outlasts a cloud session to list or tidy. |
| Tokensave [D17] [D20] | None: the cloud image has no Tokensave. |

The lead ends a turn only while an agent it started runs or while it waits for the user's answer, and its last message
starts with `Crew report:` [D44]. `/goal` keeps a session working until a condition holds and waits while subagents run
[goal], so README gives the condition on that line. An objective runs as [D44] says.

Risks, accepted with the plugin:

- No hook enforces what a worker may push or change. The lead checks the delivered commit against the verdict.
- An idle cloud VM pauses and can be reclaimed, with its unpushed commits and running agents [cloud]. Whether running
  subagents count as activity is not documented.
- Whether `AskUserQuestion` works on claude.ai/code is not documented; the lead then asks in plain text, which a goal
  takes as met.
- Worktrees lie inside the clone, so a tool that searches parent directories, such as a `node_modules` lookup, can
  read the main checkout's files. The worker's and the reviewer's prompts say so.
- A `WebFetch` that the environment's network blocks needs the domain added to the environment [tools].
- Which branch claude.ai reads a marketplace from is not documented; README assumes the default branch.

## 11. Sources

- [auth] Authentication: https://code.claude.com/docs/en/authentication
- [subagents] Subagents: https://code.claude.com/docs/en/sub-agents
- [model-config] Model configuration: https://code.claude.com/docs/en/model-config
- [usage-credits] Fable and usage credits: https://code.claude.com/docs/en/model-config#fable-and-usage-credits
- [safety-fallback] Automatic model fallback: https://code.claude.com/docs/en/model-config#automatic-model-fallback
- [api-errors] API errors in subagents: https://code.claude.com/docs/en/sub-agents#api-errors-in-subagents
- [settings] Settings and precedence: https://code.claude.com/docs/en/settings
- [managed] Managed settings: https://code.claude.com/docs/en/managed-settings
- [managed-mcp] Managed MCP: https://code.claude.com/docs/en/managed-mcp
- [memory] CLAUDE.md and memory: https://code.claude.com/docs/en/memory
- [permission-modes] Permission modes: https://code.claude.com/docs/en/permission-modes
- [worktrees] Worktrees: https://code.claude.com/docs/en/worktrees
- [agent-teams] Agent teams: https://code.claude.com/docs/en/agent-teams
- [cloud] Claude Code on the web: https://code.claude.com/docs/en/claude-code-on-the-web
- [cloud-env] Cloud environments: https://code.claude.com/docs/en/cloud-environments
- [skills] Skills: https://code.claude.com/docs/en/skills
- [goal] Keep Claude working toward a goal: https://code.claude.com/docs/en/goal
- [models] Models overview: https://platform.claude.com/docs/en/about-claude/models/overview
- [manifest] Plugin manifest: https://code.claude.com/docs/en/plugins/manifest-reference
- [loading] Plugin loading: https://code.claude.com/docs/en/plugins/loading
- [plugins-claude] Plugins on claude.ai: https://claude.com/docs/plugins/overview
- [tools] Tools reference: https://code.claude.com/docs/en/tools-reference
- [marketplace] Plugin marketplaces: https://code.claude.com/docs/en/plugins/marketplace-reference
- [plan] Claude Code with Pro or Max: https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-or-max-plan
- [cost-guide] Optimizing for cost and intelligence: https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence
- [fable] Fable models on your plan: https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan
- [changelog] Claude Code changelog: https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md
- [pat] Permissions of fine-grained tokens: https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens
- [issue-comments] REST API for issue comments: https://docs.github.com/en/rest/issues/comments
- [review-comments] REST API for pull request review comments: https://docs.github.com/en/rest/pulls/comments
- [reviews] REST API for pull request reviews: https://docs.github.com/en/rest/pulls/reviews
- [review-event] A reply starts `pull_request_review` workflows, a user report:
  https://github.com/orgs/community/discussions/124396
- [events] Events that trigger workflows:
  https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
- [tokensave] Tokensave: https://github.com/tokensave-dev/tokensave-cli
- [cacache] npm's cache library: https://github.com/npm/cacache
- [gradle-cache] Gradle, concurrent access to the dependency cache:
  https://docs.gradle.org/current/userguide/dependency_caching.html
- [gradle-lock] Gradle, a cache lock held until another process asks:
  https://github.com/gradle/gradle/blob/master/platforms/core-execution/persistent-cache/src/main/java/org/gradle/cache/internal/LockOnDemandCrossProcessCacheAccess.java
- [R1] Gloaguen et al., "Evaluating AGENTS.md", 2026: https://arxiv.org/abs/2602.11988
- [R5] Kim et al., "Correlated Errors in Large Language Models", ICML 2025: https://arxiv.org/abs/2506.07962
- [R6] Panickssery, Bowman, Feng, "LLM Evaluators Recognize and Favor Their Own Generations", 2024: https://arxiv.org/abs/2404.13076
