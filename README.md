# synex-cleaner

System maintenance tool for Synex, with a GTK4/libadwaita interface and a command-line interface.

## Tasks

- APT cache cleanup, with a choice between `autoclean` and a full clean
- journald retention policy
- Coredump cleanup
- Rotated log cleanup

Cleanups can be scheduled with a systemd timer.

## Build

    ./build.sh

## License

GPL-3.0-or-later. See `LICENSE`.