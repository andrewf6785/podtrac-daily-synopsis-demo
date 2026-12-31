# Daily podcast synopsis: Ubuntu setup

Every night at 12:00 AM server time this service reads the day that just ended from
`/podcasts/srt_today_YYYY-MM-DD`, has Claude Haiku 5.5 (low effort) write a synopsis for
10 categories plus an overall one, and pushes the result to its own dated branch.

## Install

You need Ubuntu 22.04 or later, a GitHub account that can push to the repository, and a
[Claude Console](https://platform.claude.com) account with API credits. Run everything as the
user that will own the nightly job. That user must be able to write to `/podcasts`.

1. Install the GitHub CLI and sign in. The repository is private, so cloning needs this first.

   ```bash
   sudo apt-get update && sudo apt-get install -y gh git
   ```

   ```bash
   gh auth login --hostname github.com --git-protocol https
   ```

2. Clone the setup. Naming `main` keeps the daily branches out of the copy.

   ```bash
   gh repo clone andrewf6785/podtrac-daily-synopsis-demo ~/podtrac-daily-synopsis -- --branch main --single-branch
   ```

3. Run the installer.

   ```bash
   ~/podtrac-daily-synopsis/setup/install.sh
   ```

The installer adds any missing packages, the Anthropic SDK (in `setup/.venv`) and the `ant` CLI.
It asks for the GitHub sign-in if there is none, the repository to push to, the podcasts folder,
and the Claude sign-in. On a server with no browser it prints a link: open it on any computer
and paste the code back into the terminal. The answers are saved, so running it again asks only
for what is missing. Last, it schedules the nightly job with cron.

## First run

Put one or more `.srt` files in `/podcasts/srt_today_YYYY-MM-DD`, then run this with that date:

```bash
~/podtrac-daily-synopsis/setup/.venv/bin/python ~/podtrac-daily-synopsis/setup/daily_synopsis.py --now --date 2026-12-31
```

It prints the link to the new branch. **The `.srt` files in that folder are deleted after the push.**

## What happens each night

1. Waits until no `.srt` file has arrived or changed for 5 minutes. Gives up after 3 hours.
2. Removes timestamps and combines the transcripts, with each file's name above its text.
3. If they fit in one request, sends them with the synopsis prompt. If not, splits them into
   parts of under 100,000 tokens, has Claude take notes on each part, and sends the notes with
   the synopsis prompt. Haiku 5.5 costs 5 times more per token in prompts above that size.
4. Unpacks the returned zip into the category folders, then sends the zip back for the overall readme.
5. Puts the logo, the date and the links at the top of each page, and pushes to a branch such as `December-31-Thursday-2026`. Earlier
   branches and `main` are left alone. It then updates the `gh-pages` branch, which always holds
   the newest day for the website.
6. After GitHub confirms the push, deletes the `.srt` files it used and its temporary files.

```
/podcasts/
├── srt_today_YYYY-MM-DD/     only read, then emptied of .srt files; the folder stays
└── synopsis/                 created on the first run, overwritten every day
    ├── readme.md
    ├── podtrac_logo.png
    ├── Comedy/readme.md
    └── ...                   9 more categories
```

Nothing else in `/podcasts` is touched.

## GitHub Pages

The website shows the newest day at <https://andrewf6785.github.io/podtrac-daily-synopsis-demo/>.
Turn it on once, after the first run has created the `gh-pages` branch:

1. Make the repository public: **Settings > General > Danger Zone > Change visibility**.
2. Open **Settings > Pages**. Under **Build and deployment**, set **Source** to
   **Deploy from a branch**, **Branch** to `gh-pages` and the folder to `/ (root)`, then **Save**.

Each nightly push rebuilds the site by itself. Earlier days stay in their dated branches, not on
the website. To turn the copy off, add `"pages_branch": ""` to the settings file described below.

## Keeping it running

**The Claude sign-in runs out after some weeks**, and the nightly job then fails until someone
signs in again with `~/.local/bin/ant auth login --no-browser`. To avoid that, create an API key
at <https://platform.claude.com/keys/api-keys> and save it for the job. This prompts for the key
without showing it:

```bash
(umask 077; read -rsp "API key: " key; printf %s "$key" > ~/.config/podtrac-synopsis/api_key)
```

Test whichever one is in use, for free:

```bash
~/podtrac-daily-synopsis/setup/.venv/bin/python ~/podtrac-daily-synopsis/setup/daily_synopsis.py --check
```

Read the log, including token counts:

```bash
journalctl -t podtrac-synopsis --since yesterday
```

**If a run fails**, the transcripts stay where they are. Repeat the day with the first-run command
and that day's date. Finished API work is reused, not paid for again.

If Claude declines a transcript, the run continues without it and the log names it.

**Settings** are in `~/.config/podtrac-synopsis/config.json`. The names and defaults are in
`DEFAULTS` at the top of `daily_synopsis.py`. To change repository, edit `repo` there.

**Tests** use a fake API and cost nothing:

```bash
cd ~/podtrac-daily-synopsis/setup && .venv/bin/python -m unittest
```
