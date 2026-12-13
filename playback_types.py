"""Stable Qt 5 playback enum values without loading multimedia DLLs at startup.

Kept in sync with the pinned PyQt5 version by the offline self-test.
"""


class Playback:
    StoppedState, PlayingState, PausedState = 0, 1, 2
    NoError, FormatError = 0, 2
    LoadingMedia, LoadedMedia, EndOfMedia, InvalidMedia = 2, 3, 7, 8


class AudioStatus:
    SuspendedState, NoError, IdleState = 1, 0, 3
