# TripLog hourly pull: Windows Task Scheduler setup

This folder holds the setup for running the hourly pull on your PC with Windows Task Scheduler. Nothing here has been run on your PC, and no task exists yet. The task is created **disabled**, so it will not run until you enable it yourself.

## What each file does

- **`run_hourly.ps1`** runs one pull. It goes to `C:\Users\Logan\projects\triplog`, runs `uv run python -m triplog.hourly --scheduled`, and adds the output to a log file in `logs\hourly-YYYY-MM.log`. Python reads your Unsplash key from the `UNSPLASH_ACCESS_KEY` environment variable. The script never prints or saves the key. The pull itself allows at most 50 Unsplash requests in any rolling hour, and a lock file stops two runs from overlapping. If the previous run's requests still count when a run starts, the run waits for them to turn 1 hour old, for up to 10 minutes in total.
- **`register_task.ps1`** creates the task named **TripLog hourly pull**. The task runs every hour, hidden, and whether or not you are logged in. If a run is still going when the next hour starts, the new start is skipped. If the PC was off or asleep, one run starts when it can, instead of one run for every missed hour. The task is then **disabled**.

## Before you start

1. The branch with this work must be in `C:\Users\Logan\projects\triplog`. Right now that folder is a separate copy with no link to the branch on the other computer, so copying or pulling the branch there is a step to agree on first.
2. Back up `data\triplog.duckdb` and `data\raw` before the first migration.
3. Run these once, from `C:\Users\Logan\projects\triplog` in PowerShell:

   ```powershell
   uv sync
   uv run python -m triplog.migrate
   uv run python -m triplog.boundaries --districts
   uv run python -m triplog.backfill
   uv run python -m triplog.hourly --dry-run
   ```

   `--dry-run` shows what the next run would do. It makes no request and writes nothing. `boundaries` downloads the city and ward outlines from OpenStreetMap once. `backfill` imports your saved search and detail files and makes no Unsplash request.

## Steps only you can do

### 1. Make your Unsplash key available to the scheduled task

A task that runs whether or not you are logged in does not see a key that you set only in one PowerShell window. It sees variables saved for your Windows user account. In PowerShell, run this and type the key at the prompt, so it stays out of your command history:

```powershell
[Environment]::SetEnvironmentVariable('UNSPLASH_ACCESS_KEY', (Read-Host 'Unsplash access key'), 'User')
```

To check that it is saved, without showing the key:

```powershell
[bool][Environment]::GetEnvironmentVariable('UNSPLASH_ACCESS_KEY', 'User')
```

If the key was set while you were signed in, sign out and back in, or restart, so new processes see it.

### 2. Create the task and enter your Windows password

```powershell
cd C:\Users\Logan\projects\triplog
powershell -ExecutionPolicy Bypass -File scheduler\register_task.ps1
```

The script asks for your **Windows password**. Windows needs it so the task can run when you are not logged in. The password is typed into a hidden prompt and is not saved in the script. If your account has no password, Windows does not allow this kind of task.

The script ends with `State: Disabled`.

### 3. Look at the setup before anything runs

Open **Task Scheduler**, find **TripLog hourly pull**, and check that it is disabled and that its triggers say hourly. You can also run:

```powershell
Get-ScheduledTask -TaskName 'TripLog hourly pull' | Select-Object TaskName, State
```

## Enabling the task later

Only when you are ready for hourly runs:

```powershell
Enable-ScheduledTask -TaskName 'TripLog hourly pull'
```

To pause it again: `Disable-ScheduledTask -TaskName 'TripLog hourly pull'`.

To try one run by hand first: `Start-ScheduledTask -TaskName 'TripLog hourly pull'` works only while the task is enabled. To test the script itself without the task, run `powershell -ExecutionPolicy Bypass -File scheduler\run_hourly.ps1` and read the newest file in `logs`.

## Removing the task

```powershell
Unregister-ScheduledTask -TaskName 'TripLog hourly pull' -Confirm:$false
```

This removes only the scheduled task. It does not delete the database, the saved files, or the logs.

## Things to know

- The task runs only while the PC is on. A missed hour is picked up once when the PC is available again.
- The pull stops by itself once every city that is not paused has 100 rendered photos or has stopped early. A city stops early after 3 search pages in a row with no usable photo. Cities added later start paused.
- The scripts were written on Linux and could not be run or syntax-checked with PowerShell there. Check them on the first run on your PC.
