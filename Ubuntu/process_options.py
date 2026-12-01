"""Options for non-interactive helpers; output still uses the caller's pipes/logs."""
import sys


def background_process_options(*, new_process_group=False):
    if sys.platform != 'win32':
        return {}
    # WinBase.h: CREATE_NO_WINDOW, optionally CREATE_NEW_PROCESS_GROUP.
    # Never detach/break away: children must stay in the desktop's Job Object.
    flags = 0x08000000
    if new_process_group:
        flags |= 0x00000200
    return {'creationflags': flags}
