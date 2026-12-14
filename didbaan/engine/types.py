"""What flows between the chat platforms and the core: events in, actions out. Nothing here knows a platform."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass(frozen=True)
class Button:
    text: str
    data: str                       # sent back to the core when tapped (at most 64 bytes)
    style: str | None = None        # primary | success | danger; adapters that cannot colour a button ignore it


Keyboard = list[list[Button]]


@dataclass
class Caps:
    """What a platform can do. The core never asks; the adapter adapts what the core says."""
    name: str = "console"
    markup: str = "html"            # html | markdown | plain
    buttons: bool = True
    edit: bool = True               # can a sent message be edited (the "panel" idea)
    delete: bool = True             # can the bot delete the person's own message
    photos: bool = True
    documents: bool = True
    ruler: bool = False             # the invisible width ruler (see util.fit)
    max_text: int = 4096
    max_caption: int = 1024
    max_callback: int = 64


@dataclass
class FileInfo:
    name: str
    size: int
    load: Callable[[], Awaitable[bytes]]


@dataclass
class Incoming:
    """One thing a person did: typed text, a command, a button tap or a file."""
    platform: str
    user: str                       # the platform's id of the person
    chat: str                       # where to answer
    name: str = ""
    kind: str = "text"              # text | command | callback | file
    text: str = ""
    command: str = ""               # lower-case, no slash, no @botname
    args: list[str] = field(default_factory=list)
    data: str = ""                  # callback data
    ref: Any = None                 # the platform's handle on the message (to delete it, or strip its buttons)
    ref_is_text: bool = True        # the tapped message is a plain text message (so it can serve as the panel)
    file: FileInfo | None = None
    caps: Caps = field(default_factory=Caps)


# -- actions the core asks an adapter to carry out, in order ---------------------------------------------------------
@dataclass
class Show:                         # (re)write the person's panel message
    text: str
    kb: Keyboard | None = None
    new: bool = False               # a fresh message instead of editing the panel
    menu: bool = False              # this message is the live main menu (refreshed at midnight)


@dataclass
class Send:                         # a standalone message that is not the panel
    text: str
    kb: Keyboard | None = None


@dataclass
class Photo:
    png: bytes
    caption: str = ""
    kb: Keyboard | None = None


@dataclass
class Document:
    data: bytes
    filename: str
    caption: str = ""


@dataclass
class Typing:
    what: str = "typing"            # typing | photo


@dataclass
class DeleteSource:                 # remove the person's own message (keeps the chat clean, hides bank details)
    pass


@dataclass
class Strip:                        # take the buttons off a message
    ref: Any = None


@dataclass
class RefreshMenu:                  # rewrite the person's live menu message in place; never sends a new one
    text: str
    kb: Keyboard | None = None


@dataclass
class DetachPanel:                  # the next Show starts a new message
    pass


Action = Show | Send | Photo | Document | Typing | DeleteSource | Strip | DetachPanel | RefreshMenu
