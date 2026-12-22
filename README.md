# Atlas Data Card

Daten Institut plans every project with a data partner from one short, standard overview of the archive. This skill lets your own AI coding agent build that overview on your computer. You review the result and decide whether to add it to Atlas.

## What you get

One folder with:

| File | Content |
|---|---|
| `spec.json` | The file you add to Atlas: the data format specification and the full file inventory |
| `Data Card.pdf` | The same numbers as a report of about three pages |
| `Inventory.xlsx` | The file inventory as a workbook |
| `profile.json` | How the numbers were measured |
| `Private - do not send` | The names of your files and folders behind the IDs, with a checksum of every file. It stays with you |

The inventory has one row for every file: ID, type, content, size, date and status. Every content counts once, and a duplicate names the file it repeats.

| Industry | Counted besides files, sizes, formats, years and languages |
|---|---|
| `general` | Git repositories, commits and people, lines of code, test files, copyleft licences, pull requests with their reviews and tickets, chat messages, customer records, email |
| `cad` | Projects and what each holds, own and standard parts, parts with a drawing, revisions, drawing sheets, lines in bills of materials, CAD programs |
| `bio` | Instrument runs, imaging, sequences, sample lists, protocols, quality records |
| `gaming` | Game projects by engine, models, textures, play sessions, playtests, bug records, builds |

Tickets, chats and customer records are counted from exports, for example from Jira, Linear, Zendesk, Slack, HubSpot or Salesforce. Put them into a folder you select.

## What stays private

- Everything runs on your computer. The scan reads only the drives and folders you name and never changes, moves or deletes a file.
- `spec.json`, `profile.json`, the PDF and the workbook hold counts, sizes, dates and IDs only: no file names, folder names, client names, project numbers, e-mail addresses or text.
- Of a Git repository, only the number and dates of its commits and the number of authors are kept.
- Files and folders named like a store for keys or passwords are not opened.
- Nothing is sent automatically. During the scan, network access is off. Only the setup downloads the Python packages from PyPI, never your data.
- Your agent sees your request, the folders you name and the totals. Your AI provider processes this under the terms of your account.

## What you need

- Windows, macOS or Linux with Python 3.12 to 3.15. On Windows, install Python from [python.org](https://www.python.org/downloads/). Then open a new terminal, run `python --version` once, and restart your agent.
- Claude Code, OpenAI Codex, Cursor or another coding agent that can run commands and read files.
- The path of your full archive: a folder, a whole drive or a network share, for example `/Volumes/Archive`, `D:\` or `\\server\share`. Several are possible. A scan on the file server itself is the fastest.
- Free disk space at least as large as the largest compressed archive, for temporary unpacking.
- For RAR and 7z archives, a tool such as 7-Zip. ZIP archives need nothing extra.
- Files in Google Drive, OneDrive or Dropbox: set the folder to be available offline first. Files that exist only online are counted but not read.

## Time

One command reads every file once, including the files inside compressed archives. A few thousand files take minutes, several hundred gigabytes can take several hours. If the scan stops, for example because the computer was switched off or the drive was disconnected, the same command continues where it stopped.

## How to run

1. Open Claude Code, Codex or Cursor in an empty working folder.
2. Copy the text below into the agent, replace the industry (`general`, `cad`, `bio` or `gaming`) and the two paths, and send it.
3. Confirm that you may use the data when the agent asks.
4. Review the PDF.
5. In Atlas, open your project, choose Inventory and add `spec.json`.

```text
Please create an Atlas Data Card with the full data format specification
and file inventory. The industry is: cad

1. Download two files from the release atlas-data-card-v4.0.0 of
   https://github.com/Dateninstitut/atlas-skills
   namely atlas-data-card-v4.0.0.tar.gz and SHA256SUMS.
   Verify the checksum with: shasum -a 256 -c SHA256SUMS --ignore-missing
   (on Linux and in Git Bash on Windows: sha256sum -c SHA256SUMS --ignore-missing;
   in PowerShell: (Get-FileHash atlas-data-card-v4.0.0.tar.gz).Hash must equal
   the value in SHA256SUMS, ignoring upper and lower case). Stop if it fails.
2. Unpack the archive into this working folder (tar -xzf works on Windows too).
3. Read atlas-data-card/SKILL.md completely and follow it step by step.
4. The full archive is in: /path/to/the/archive
   Put the report in: /path/to/an/empty/report/folder
   (on Windows for example: D:\Archive and C:\Users\Name\Atlas\Report)
5. Run the one Data Card command of the skill (start.py) until it ends.
   It counts every file and writes spec.json and the PDF. Then show me the PDF.
```

You can also install the folder `skills/atlas-data-card` as a skill: in `.claude/skills` for Claude Code, in `.agents/skills` for Codex, Cursor and other agents.

## Without an agent

Unpack the release and run the same command in a terminal:

```sh
python3 atlas-data-card/start.py --edition cad --source "/Volumes/Archive" --output "$HOME/Atlas scans"
```

`--source` can be repeated. `--drives` shows the connected drives, `--help` all options. On Windows, write `py -3` instead of `python3`.

## Without internet access

Download the packages on another computer with the same system and the same Python version, and take the folder along:

```sh
python3 -m pip download --require-hashes --only-binary=:all: -r atlas-data-card/scan/requirements.lock -d packages
```

Then add `--packages packages` to the command.

## Security

Every release has a `SHA256SUMS` file and is never changed after publication; a fix gets a new version number. To report a problem, contact Daten Institut through [dateninstitut.ch](https://dateninstitut.ch). Do not include file contents or personal data.

## License

Apache License 2.0, see [LICENSE](LICENSE). Adapted from the TGDC Data Card 1.6.0 of The General Data Company, see [NOTICE.txt](skills/atlas-data-card/NOTICE.txt).
