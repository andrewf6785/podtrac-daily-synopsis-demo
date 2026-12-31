# Daily podcast synopsis: Ubuntu setup

Every night at 11:55 PM server time this service pulls that day's transcripts from
`srt_today_YYYY-MM-DD` in cloud storage (OneDrive, through rclone), has Claude Haiku 5.5 (low effort) write a synopsis for
10 categories plus an overall one, and pushes the result to its own dated branch.

## Install

You need Ubuntu 22.04 or later, a GitHub account that can push to the repository, and a
[Claude Console](https://platform.claude.com) account with API credits, and the OneDrive account
that all the transcript servers upload to. Run everything as the
user that will own the nightly job. That user must be able to write to `/podcasts`.

1. Install the GitHub CLI and sign in.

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

The installer adds any missing packages, rclone, the Anthropic SDK (in `setup/.venv`) and the
`ant` CLI. It asks for the GitHub sign-in if there is none, the repository to push to, the local
folder, the rclone remote, the OneDrive sign-in and the Claude sign-in. For Claude on a server
with no browser, it prints a link: open it on any computer and paste the code back. The answers are saved, so running it again asks only
for what is missing. Last, it schedules the nightly job with cron.

### Signing in to OneDrive on a server with no browser

1. Answer `n` when rclone asks about using a web browser.
2. On a computer that has a browser and rclone, run the command it shows,
   `rclone authorize "onedrive"`, and sign in there.
3. Paste the result back into the server's terminal, then accept the drive it finds.

If rclone already has a working remote on this server, give its name when the installer asks, and
no sign-in is needed. A name such as `onedrive:transcripts` works if the day folders are not at
the top level. To check or repeat the sign-in at any time:

```bash
~/podtrac-daily-synopsis/setup/.venv/bin/python ~/podtrac-daily-synopsis/setup/daily_synopsis.py --cloud
```

## Uploading from the other servers

Each server uploads its `.srt` files to **its own subfolder** of the day's folder, and finishes
before 11:55 PM on this server's clock:

```bash
rclone copy /path/to/srt/files "onedrive:srt_today_$(date +%F)/$(hostname)" --include "*.srt"
```

The subfolder (here the server's host name, which must differ between servers) matters: OneDrive
cannot hold two files with the same name in one folder, so without it the later upload replaces
the earlier one. When the files are pulled they all go into one local folder, and files that share
a name get a number: `show.srt`, `show_1.srt`, `show_2.srt`.

## First run

Put one or more `.srt` files in `srt_today_YYYY-MM-DD` on OneDrive, then run this with that date:

```bash
~/podtrac-daily-synopsis/setup/.venv/bin/python ~/podtrac-daily-synopsis/setup/daily_synopsis.py --now --date 2026-12-31
```

It prints the link to the new branch. **The `.srt` files it used are
deleted after the push, on OneDrive and locally.**

## What happens each night

1. At 11:55 PM, copies the day's `.srt` files from OneDrive to the same folder name in `/podcasts`,
   numbering files that share a name.
   It then looks for new files every minute, and starts when none have come for 5 minutes. It
   retries network faults, and gives up after 3 hours. Files uploaded later are not included.
2. Removes timestamps and combines the transcripts, with each file's name above its text.
3. If they fit in one request, sends them with the synopsis prompt. If not, splits them into
   parts of under 100,000 tokens, has Claude take notes on each part, and sends the notes with
   the synopsis prompt. Haiku 5.5 costs 5 times more per token in prompts above that size.
4. Unpacks the returned zip into the category folders, then sends the zip back for the overall readme.
5. Puts Contact Us, the logo, the date and the links at the top of each page, and pushes to a
   branch such as `December-31-Thursday-2026`. Earlier branches and `main` are left alone. It then
   updates the `gh-pages` branch, which always holds the newest day for the website.
6. After GitHub confirms the push, deletes the `.srt` files it used, on OneDrive and locally,
   and its temporary files. The folders stay, and so does any file that was added or replaced on
   OneDrive during the run. Deleted files go to the OneDrive recycle bin first.

```
/podcasts/
├── srt_today_YYYY-MM-DD/     copied from OneDrive, then emptied of .srt files; the folder stays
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

**If a run fails**, the transcripts stay where they are, on OneDrive and locally. Repeat the day with the first-run command
and that day's date. Finished API work is reused, not paid for again.

If Claude declines a transcript, the run continues without it and the log names it.

**Settings** are in `~/.config/podtrac-synopsis/config.json`. The names and defaults are in
`DEFAULTS` at the top of `daily_synopsis.py`. To change the repository or
the rclone remote, edit `repo` or `cloud` there.

**To update** this service, pull and run the installer again. It asks only for new settings:

```bash
git -C ~/podtrac-daily-synopsis pull --ff-only && ~/podtrac-daily-synopsis/setup/install.sh
```

**Tests** use a fake API and a local folder in place of OneDrive, and cost nothing. They need rclone:

```bash
cd ~/podtrac-daily-synopsis/setup && .venv/bin/python -m unittest
```
