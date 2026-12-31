# Daily Synopsis Demo
This is a demo of a daily synopsis website using github pages, built for podtrac as an addition to a larger backend project.

https://andrewf6785.github.io/podtrac-daily-synopsis-demo/

## How it works
1. During the day, any number of servers upload podcast transcripts (`.srt`) to `srt_today_YYYY-MM-DD` on OneDrive, each to its own subfolder.
2. At 11:55 PM, one server pulls that folder with rclone, and numbers files that share a name.
3. Claude Haiku 5.5 writes a synopsis of what the day's podcasts talked about in each of 10 categories, and one overall synopsis.
4. The result is pushed to GitHub, and the website updates. The transcripts are then deleted from OneDrive.

## Branches
- `main`: the code, in [`setup`](setup)
- `gh-pages`: the website, always the newest day
- One branch per day, such as `December-31-Thursday-2026`

## Setup
To install or update the service on an Ubuntu server, follow [setup/linux_setup.md](setup/linux_setup.md).
