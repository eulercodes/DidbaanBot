"""People and who may see what: users, chat identities, workspaces, memberships, invites and account linking.

Everything here is blocking database work. The engine calls it from worker threads.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, update

from didbaan import config, templates
from didbaan.db import Database
from didbaan.models import (
    KV,
    ROLES,
    AuditEvent,
    Identity,
    Invite,
    LinkCode,
    Membership,
    Session,
    User,
    Workspace,
)
from didbaan.store import seed_workspace

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"        # no 0/O/1/I/L: easy to read out and type
CODE_LENGTH = 8
INVITE_DAYS = 7
LINK_MINUTES = 10


class AccountError(Exception):
    """Something the person can fix or should know; the message is shown to them."""


def utcnow():
    return datetime.now(timezone.utc)


def _aware(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)      # SQLite hands datetimes back without a zone


def new_code():
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    return raw[:4] + "-" + raw[4:]


def normalise_code(text):
    return re.sub(r"[^A-Z0-9]", "", str(text).upper())


def hash_code(text):
    return hashlib.sha256(normalise_code(text).encode()).hexdigest()


def role_rank(role):
    return ROLES.index(role) if role in ROLES else -1


def can(role, need):
    """Does `role` reach at least `need` (viewer < editor < owner)?"""
    return role_rank(role) >= role_rank(need) >= 0


class Accounts:
    def __init__(self, db: Database):
        self.db = db

    # -- users and identities --------------------------------------------------------------------------------------
    @staticmethod
    def _user_dict(u: User):
        return {"id": u.id, "name": u.name, "locale": u.locale, "active_workspace_id": u.active_workspace_id,
                "settings": dict(u.settings or {}), "disabled": u.disabled}

    @staticmethod
    def _identity_dict(i: Identity):
        return {"id": i.id, "platform": i.platform, "external_id": i.external_id, "chat_id": i.chat_id,
                "user_id": i.user_id, "name": i.display_name, "meta": dict(i.meta or {})}

    def find_identity(self, platform, external_id):
        with self.db.session() as s:
            i = s.scalars(select(Identity).where(Identity.platform == platform,
                                                 Identity.external_id == str(external_id))).first()
            return self._identity_dict(i) if i else None

    def sign_up(self, platform, external_id, chat_id, display_name, locale="en"):
        """A new person with their first chat identity. Returns (user dict, identity dict)."""
        name = (display_name or "").strip()[:120] or "friend"
        with self.db.session() as s:
            u = User(name=name, locale=locale, settings={})
            s.add(u)
            s.flush()
            i = Identity(platform=platform, external_id=str(external_id), chat_id=str(chat_id), user_id=u.id,
                         display_name=name, meta={})
            s.add(i)
            s.flush()
            return self._user_dict(u), self._identity_dict(i)

    def touch(self, identity_id, name=None):
        with self.db.session() as s:
            i = s.get(Identity, identity_id)
            if i is None:
                return
            now = utcnow()
            i.last_seen_at = now
            s.get(User, i.user_id).last_seen_at = now
            if name and name != i.display_name:
                i.display_name = name[:120]

    def user(self, user_id):
        with self.db.session() as s:
            u = s.get(User, user_id)
            return self._user_dict(u) if u else None

    def update_settings(self, user_id, **changes):
        """Merge keys into the person's settings; a value of None removes the key."""
        with self.db.session() as s:
            u = s.get(User, user_id)
            st = dict(u.settings or {})
            for k, v in changes.items():
                if v is None:
                    st.pop(k, None)
                else:
                    st[k] = v
            u.settings = st
            return st

    def rename_user(self, user_id, name):
        with self.db.session() as s:
            s.get(User, user_id).name = name.strip()[:120] or "friend"

    def set_identity_meta(self, identity_id, **changes):
        with self.db.session() as s:
            i = s.get(Identity, identity_id)
            if i is None:
                return {}
            m = dict(i.meta or {})
            for k, v in changes.items():
                if v is None:
                    m.pop(k, None)
                else:
                    m[k] = v
            i.meta = m
            return m

    def identities_of(self, user_id):
        with self.db.session() as s:
            rows = s.scalars(select(Identity).where(Identity.user_id == user_id)
                             .order_by(Identity.last_seen_at.desc().nullslast(), Identity.id))
            return [self._identity_dict(i) for i in rows]

    # -- workspaces ------------------------------------------------------------------------------------------------
    @staticmethod
    def _ws_dict(w: Workspace, role=None):
        return {"id": w.id, "name": w.name, "kind": w.kind, "currency": w.currency, "timezone": w.timezone,
                "role": role}

    def create_workspace(self, user_id, name, kind="personal", currency="Toman", tz=None):
        if kind not in templates.KIND_LABEL:
            raise AccountError("Unknown kind of budget.")
        name = (name or "").strip()[:80] or templates.KIND_DEFAULT_NAME[kind]
        with self.db.session() as s:
            owned = s.scalar(select(func.count()).select_from(Membership)
                             .where(Membership.user_id == user_id, Membership.role == "owner"))
            if owned >= config.MAX_WORKSPACES_PER_USER:
                raise AccountError(f"You already own {owned} budgets, which is the limit.")
            w = Workspace(name=name, kind=kind, currency=(currency or "Toman")[:16],
                          timezone=tz or getattr(config.TZ, "key", "Asia/Tehran"), created_by=user_id, state={})
            s.add(w)
            s.flush()
            s.add(Membership(workspace_id=w.id, user_id=user_id, role="owner"))
            seed_workspace(s, w.id, kind)
            s.get(User, user_id).active_workspace_id = w.id
            s.add(AuditEvent(workspace_id=w.id, user_id=user_id, action="workspace.create", detail={"kind": kind}))
            return self._ws_dict(w, "owner")

    def workspace(self, workspace_id):
        with self.db.session() as s:
            w = s.get(Workspace, workspace_id)
            return self._ws_dict(w) if w else None

    def memberships(self, user_id):
        """The person's workspaces: [{id, name, kind, role, members}], oldest first."""
        with self.db.session() as s:
            rows = s.execute(select(Workspace, Membership.role).join(Membership, Membership.workspace_id == Workspace.id)
                             .where(Membership.user_id == user_id).order_by(Workspace.id)).all()
            counts = dict(s.execute(select(Membership.workspace_id, func.count()).where(
                Membership.workspace_id.in_([w.id for w, _ in rows])).group_by(Membership.workspace_id)).all()) if rows else {}
            return [dict(self._ws_dict(w, role), members=counts.get(w.id, 1)) for w, role in rows]

    def role_of(self, user_id, workspace_id):
        if workspace_id is None:
            return None
        with self.db.session() as s:
            return s.scalar(select(Membership.role).where(Membership.user_id == user_id,
                                                          Membership.workspace_id == workspace_id))

    def current(self, user_id):
        """(workspace dict with the person's role, or None). Repairs the active workspace when it went away."""
        with self.db.session() as s:
            u = s.get(User, user_id)
            wid = u.active_workspace_id
            role = s.scalar(select(Membership.role).where(Membership.user_id == user_id,
                                                          Membership.workspace_id == wid)) if wid else None
            if role is None:
                first = s.execute(select(Workspace, Membership.role).join(Membership, Membership.workspace_id == Workspace.id)
                                  .where(Membership.user_id == user_id).order_by(Workspace.id).limit(1)).first()
                if first is None:
                    u.active_workspace_id = None
                    return None
                u.active_workspace_id = first[0].id
                return self._ws_dict(first[0], first[1])
            return self._ws_dict(s.get(Workspace, wid), role)

    def set_active(self, user_id, workspace_id):
        with self.db.session() as s:
            if s.scalar(select(Membership.id).where(Membership.user_id == user_id,
                                                    Membership.workspace_id == workspace_id)) is None:
                raise AccountError("You are not part of that budget.")
            s.get(User, user_id).active_workspace_id = workspace_id

    def _require_owner(self, s, user_id, workspace_id):
        if s.scalar(select(Membership.role).where(Membership.user_id == user_id,
                                                  Membership.workspace_id == workspace_id)) != "owner":
            raise AccountError("Only an owner can do that.")

    def update_workspace(self, workspace_id, actor_id, name=None, currency=None, kind=None, tz=None):
        with self.db.session() as s:
            self._require_owner(s, actor_id, workspace_id)
            w = s.get(Workspace, workspace_id)
            if name is not None:
                w.name = name.strip()[:80] or w.name
            if currency is not None:
                w.currency = currency.strip()[:16] or w.currency
            if tz is not None:
                w.timezone = tz
            if kind is not None and kind != w.kind:
                if kind not in templates.KIND_LABEL:
                    raise AccountError("Unknown kind of budget.")
                n = s.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == workspace_id))
                if n > templates.MAX_MEMBERS[kind]:
                    raise AccountError(f"{n} people are in this budget, more than a {templates.KIND_LABEL[kind].lower()} "
                                       f"budget holds ({templates.MAX_MEMBERS[kind]}). Remove some first.")
                s.add(AuditEvent(workspace_id=workspace_id, user_id=actor_id, action="workspace.kind",
                                 detail={"from": w.kind, "to": kind}))
                w.kind = kind          # the categories stay as they are: only the member limit and the wording change
            return self._ws_dict(w)

    def delete_workspace(self, workspace_id, actor_id):
        """Removes the workspace and ALL its data. Owners only."""
        with self.db.session() as s:
            self._require_owner(s, actor_id, workspace_id)
            s.execute(update(User).where(User.active_workspace_id == workspace_id).values(active_workspace_id=None))
            s.execute(delete(Workspace).where(Workspace.id == workspace_id))

    # -- members -----------------------------------------------------------------------------------------------------
    def members(self, workspace_id):
        with self.db.session() as s:
            rows = s.execute(select(User, Membership).join(Membership, Membership.user_id == User.id)
                             .where(Membership.workspace_id == workspace_id).order_by(Membership.id)).all()
            plat = {}
            for i in s.scalars(select(Identity).where(Identity.user_id.in_([u.id for u, _ in rows]))):
                plat.setdefault(i.user_id, []).append(i.platform)
            return [{"user_id": u.id, "name": u.name, "role": m.role, "platforms": sorted(set(plat.get(u.id, [])))}
                    for u, m in rows]

    def _owners(self, s, workspace_id):
        return s.scalar(select(func.count()).select_from(Membership)
                        .where(Membership.workspace_id == workspace_id, Membership.role == "owner"))

    def set_role(self, workspace_id, actor_id, target_id, role):
        if role not in ROLES:
            raise AccountError("Unknown role.")
        with self.db.session() as s:
            self._require_owner(s, actor_id, workspace_id)
            m = s.scalars(select(Membership).where(Membership.workspace_id == workspace_id,
                                                   Membership.user_id == target_id)).first()
            if m is None:
                raise AccountError("That person is not in this budget.")
            if m.role == "owner" and role != "owner" and self._owners(s, workspace_id) <= 1:
                raise AccountError("A budget needs at least one owner. Make someone else an owner first.")
            s.add(AuditEvent(workspace_id=workspace_id, user_id=actor_id, action="member.role",
                             detail={"user": target_id, "from": m.role, "to": role}))
            m.role = role

    def remove_member(self, workspace_id, actor_id, target_id):
        """An owner removes someone, or a person removes themselves (leaves)."""
        with self.db.session() as s:
            if actor_id != target_id:
                self._require_owner(s, actor_id, workspace_id)
            m = s.scalars(select(Membership).where(Membership.workspace_id == workspace_id,
                                                   Membership.user_id == target_id)).first()
            if m is None:
                raise AccountError("That person is not in this budget.")
            if m.role == "owner" and self._owners(s, workspace_id) <= 1:
                raise AccountError("You are the only owner. Make someone else an owner, or delete the budget.")
            s.add(AuditEvent(workspace_id=workspace_id, user_id=actor_id, action="member.remove",
                             detail={"user": target_id}))
            s.delete(m)
            u = s.get(User, target_id)
            if u and u.active_workspace_id == workspace_id:
                u.active_workspace_id = None

    # -- invites -----------------------------------------------------------------------------------------------------
    def create_invite(self, workspace_id, actor_id, role=None, days=INVITE_DAYS, max_uses=1):
        with self.db.session() as s:
            self._require_owner(s, actor_id, workspace_id)
            w = s.get(Workspace, workspace_id)
            role = role or templates.DEFAULT_INVITE_ROLE[w.kind]
            if role not in ROLES:
                raise AccountError("Unknown role.")
            n = s.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == workspace_id))
            if n >= templates.MAX_MEMBERS[w.kind]:
                raise AccountError(f"A {templates.KIND_LABEL[w.kind].lower()} budget holds "
                                   f"{templates.MAX_MEMBERS[w.kind]} {'person' if templates.MAX_MEMBERS[w.kind] == 1 else 'people'} "
                                   "and it is full.")
            for _ in range(5):
                code = new_code()
                if s.scalar(select(Invite.id).where(Invite.code_hash == hash_code(code))) is None:
                    break
            s.add(Invite(workspace_id=workspace_id, code_hash=hash_code(code), role=role, created_by=actor_id,
                         expires_at=utcnow() + timedelta(days=days), max_uses=max(1, int(max_uses))))
            s.add(AuditEvent(workspace_id=workspace_id, user_id=actor_id, action="invite.create", detail={"role": role}))
            return code

    def revoke_invites(self, workspace_id, actor_id):
        with self.db.session() as s:
            self._require_owner(s, actor_id, workspace_id)
            res = s.execute(update(Invite).where(Invite.workspace_id == workspace_id, Invite.revoked.is_(False))
                            .values(revoked=True))
            return res.rowcount

    def open_invites(self, workspace_id):
        with self.db.session() as s:
            rows = s.scalars(select(Invite).where(Invite.workspace_id == workspace_id, Invite.revoked.is_(False),
                                                  Invite.expires_at > utcnow()))
            return [{"role": i.role, "uses": i.uses, "max_uses": i.max_uses} for i in rows if i.uses < i.max_uses]

    def invite_preview(self, code):
        """What an invite code opens, without using it: (workspace name, kind, role) or None."""
        with self.db.session() as s:
            inv = s.scalars(select(Invite).where(Invite.code_hash == hash_code(code))).first()
            if inv is None or inv.revoked or _aware(inv.expires_at) < utcnow() or inv.uses >= inv.max_uses:
                return None
            w = s.get(Workspace, inv.workspace_id)
            return {"name": w.name, "kind": w.kind, "role": inv.role}

    def redeem_invite(self, user_id, code):
        """Adds the person to the workspace the code belongs to and makes it their active one."""
        h = hash_code(code)
        with self.db.session() as s:
            inv = s.scalars(select(Invite).where(Invite.code_hash == h)).first()
            if inv is None or inv.revoked or _aware(inv.expires_at) < utcnow():
                raise AccountError("That code is not valid, or it has expired. Ask for a new one.")
            if inv.uses >= inv.max_uses:
                raise AccountError("That code has already been used. Ask for a new one.")
            w = s.get(Workspace, inv.workspace_id)
            if s.scalar(select(Membership.id).where(Membership.workspace_id == w.id, Membership.user_id == user_id)):
                s.get(User, user_id).active_workspace_id = w.id
                raise AccountError(f"You are already in {w.name}. I switched you to it.")
            n = s.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == w.id))
            if n >= templates.MAX_MEMBERS[w.kind]:
                raise AccountError(f"{w.name} is full.")
            taken = s.execute(update(Invite).where(Invite.id == inv.id, Invite.uses < Invite.max_uses)
                              .values(uses=Invite.uses + 1)).rowcount
            if not taken:                                  # somebody else used the last place a moment ago
                raise AccountError("That code has already been used. Ask for a new one.")
            s.add(Membership(workspace_id=w.id, user_id=user_id, role=inv.role))
            s.get(User, user_id).active_workspace_id = w.id
            s.add(AuditEvent(workspace_id=w.id, user_id=user_id, action="member.join", detail={"role": inv.role}))
            return self._ws_dict(w, inv.role)

    # -- linking a second chat account ---------------------------------------------------------------------------------
    def create_link_code(self, user_id):
        with self.db.session() as s:
            s.execute(delete(LinkCode).where(LinkCode.user_id == user_id))
            code = new_code()
            s.add(LinkCode(user_id=user_id, code_hash=hash_code(code),
                           expires_at=utcnow() + timedelta(minutes=LINK_MINUTES)))
            return code

    def link_identity(self, platform, external_id, chat_id, display_name, code):
        """Attaches this chat account to the person who made the code. The account must not belong to anybody yet."""
        with self.db.session() as s:
            lc = s.scalars(select(LinkCode).where(LinkCode.code_hash == hash_code(code))).first()
            if lc is None or lc.used or _aware(lc.expires_at) < utcnow():
                raise AccountError("That link code is not valid or has expired. Make a new one with /link.")
            if s.scalars(select(Identity).where(Identity.platform == platform,
                                                Identity.external_id == str(external_id))).first():
                raise AccountError("This chat account already has its own budget account. It cannot be merged.")
            if s.scalars(select(Identity).where(Identity.user_id == lc.user_id, Identity.platform == platform)).first():
                raise AccountError(f"Your account already has a {platform} chat linked.")
            lc.used = True
            name = (display_name or "").strip()[:120] or "friend"
            i = Identity(platform=platform, external_id=str(external_id), chat_id=str(chat_id), user_id=lc.user_id,
                         display_name=name, meta={})
            s.add(i)
            s.flush()
            return self._user_dict(s.get(User, lc.user_id)), self._identity_dict(i)

    def unlink_identity(self, user_id, identity_id):
        with self.db.session() as s:
            ids = list(s.scalars(select(Identity).where(Identity.user_id == user_id)))
            if len(ids) <= 1:
                raise AccountError("That is your only chat account, so it cannot be removed.")
            s.execute(delete(Identity).where(Identity.id == identity_id, Identity.user_id == user_id))

    # -- deleting a person ---------------------------------------------------------------------------------------------
    def delete_user(self, user_id):
        """Deletes the person, their chat links, and every budget they are the only member of. Refuses when they are
        the only owner of a budget that other people still use."""
        with self.db.session() as s:
            mine = s.execute(select(Membership).where(Membership.user_id == user_id)).scalars().all()
            for m in mine:
                n = s.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == m.workspace_id))
                if n > 1 and m.role == "owner" and self._owners(s, m.workspace_id) <= 1:
                    w = s.get(Workspace, m.workspace_id)
                    raise AccountError(f"You are the only owner of {w.name}, which others use. Make someone else an "
                                       "owner, or remove them, first.")
            for m in mine:
                n = s.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == m.workspace_id))
                if n == 1:
                    s.execute(update(User).where(User.active_workspace_id == m.workspace_id).values(active_workspace_id=None))
                    s.execute(delete(Workspace).where(Workspace.id == m.workspace_id))
            s.execute(delete(User).where(User.id == user_id))

    # -- sessions (where a person is in a conversation) ------------------------------------------------------------
    def load_session(self, user_id):
        from didbaan.engine.codec import loads
        with self.db.session() as s:
            row = s.get(Session, user_id)
            if row is None:
                return {}
            try:
                data = loads(row.data)
            except Exception:
                return {}
            return data if isinstance(data, dict) else {}

    def save_session(self, user_id, data):
        from didbaan.engine.codec import dumps
        text = dumps(data)
        with self.db.session() as s:
            row = s.get(Session, user_id)
            if row is None:
                s.add(Session(user_id=user_id, data=text, updated_at=utcnow()))
            else:
                row.data, row.updated_at = text, utcnow()

    # -- notifications -------------------------------------------------------------------------------------------------
    def workspace_ids(self):
        with self.db.session() as s:
            return list(s.scalars(select(Workspace.id).order_by(Workspace.id)))

    def recipients(self, workspace_id, switch=None):
        """One identity per member (the one used most recently), for messages the bot starts itself.
        `switch` is a user-settings key that must not be False (for example 'reminders')."""
        with self.db.session() as s:
            users = s.scalars(select(User).join(Membership, Membership.user_id == User.id)
                              .where(Membership.workspace_id == workspace_id, User.disabled.is_(False))).all()
            out = []
            for u in users:
                if switch and (u.settings or {}).get(switch) is False:
                    continue
                i = s.scalars(select(Identity).where(Identity.user_id == u.id)
                              .order_by(Identity.last_seen_at.desc().nullslast(), Identity.id).limit(1)).first()
                if i is not None:
                    out.append({"user": self._user_dict(u), "identity": self._identity_dict(i)})
            return out

    # -- small global helpers ----------------------------------------------------------------------------------------
    def rate_hit(self, key, limit, window):
        """True while `key` has been used fewer than `limit` times in the last `window` seconds (and counts this use)."""
        now = time.time()
        with self.db.session() as s:
            row = s.get(KV, f"rate:{key}")
            hits = [t for t in (row.value if row else []) if now - t < window]
            if len(hits) >= limit:
                return False
            hits.append(now)
            if row is None:
                s.add(KV(key=f"rate:{key}", value=hits))
            else:
                row.value = hits
            return True

    def rate_peek(self, key, limit, window):
        now = time.time()
        with self.db.session() as s:
            row = s.get(KV, f"rate:{key}")
            return len([t for t in (row.value if row else []) if now - t < window]) < limit

    def kv_get(self, key, default=None):
        with self.db.session() as s:
            row = s.get(KV, key)
            return row.value if row else default

    def kv_update(self, key, fn, default=None):
        with self.db.session() as s:
            row = s.get(KV, key)
            value = json.loads(json.dumps(row.value if row else default))
            new = fn(value)
            new = value if new is None else new
            if row is None:
                s.add(KV(key=key, value=new))
            else:
                row.value = new
            return new

    def stats(self):
        """Counts only; never any budget data."""
        with self.db.session() as s:
            def count(model):
                return s.scalar(select(func.count()).select_from(model))
            from didbaan.models import Transaction
            return {"users": count(User), "identities": count(Identity), "workspaces": count(Workspace),
                    "entries": count(Transaction)}

    def audit(self, workspace_id, user_id, action, **detail):
        with self.db.session() as s:
            s.add(AuditEvent(workspace_id=workspace_id, user_id=user_id, action=action, detail=detail))
