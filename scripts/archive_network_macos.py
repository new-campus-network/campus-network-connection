"""Write a standard UTF-8 ZIP with Unix executable modes and no symlink entries.

Some ditto ZIPs omit the UTF-8 flag. Explicit flags keep 1.1 updaters able to
identify a Chinese app-bundle name before ditto extracts it.
"""
from pathlib import Path
import sys
from zipfile import ZipFile,ZIP_DEFLATED


def archive_app(source,destination):
    source=Path(source).resolve()
    if not source.is_dir() or source.suffix!='.app':raise ValueError('Expected an app bundle')
    entries=[source,*sorted(source.rglob('*'))]
    if any(path.is_symlink() for path in entries):raise ValueError('Updater does not support symlink bundles')
    with ZipFile(destination,'w',compression=ZIP_DEFLATED,compresslevel=6) as archive:
        for path in entries:archive.write(path,Path(source.name)/path.relative_to(source))

if __name__=='__main__':archive_app(*sys.argv[1:])
