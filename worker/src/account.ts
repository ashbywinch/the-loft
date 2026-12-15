/** One D1 account row as the Worker sees it — the allowlist entry and its binding. */

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export const ACCOUNT_ROLES = ["owner", "curator", "viewer"] as const;
export type AccountRole = (typeof ACCOUNT_ROLES)[number];

export const ACCOUNT_STATUSES = ["invited", "active", "disabled"] as const;
export type AccountStatus = (typeof ACCOUNT_STATUSES)[number];

export interface AccountRow {
  account_id: string;
  email: string;
  subject: string | null;
  person_id: string | null;
  role: string;
  status: string;
  invited_at: string;
  activated_at: string | null;
  last_seen_at: string | null;
  updated_at: string;
}

export interface AccountWire {
  account_id: string;
  email: string;
  subject: string | null;
  person_id: string | null;
  role: AccountRole;
  status: AccountStatus;
  invited_at: string;
  activated_at: string | null;
  last_seen_at: string | null;
  updated_at: string;
}

export class Account {
  readonly account_id: string;
  readonly email: string;
  readonly subject: string | null;
  readonly person_id: string | null;
  readonly role: AccountRole;
  readonly status: AccountStatus;
  readonly invited_at: string;
  readonly activated_at: string | null;
  readonly last_seen_at: string | null;
  readonly updated_at: string;

  constructor(init: AccountWire) {
    if (!init.account_id.trim()) {
      throw new Error("an account needs an id");
    }
    const email = init.email.trim().toLowerCase();
    if (!EMAIL_RE.test(email)) {
      throw new Error(`invalid account email: ${init.email}`);
    }
    if (!ACCOUNT_ROLES.includes(init.role)) {
      throw new Error(`unknown account role: ${init.role}`);
    }
    if (!ACCOUNT_STATUSES.includes(init.status)) {
      throw new Error(`unknown account status: ${init.status}`);
    }
    if (!init.invited_at || !init.updated_at) {
      throw new Error("an account needs invited_at and updated_at");
    }
    this.account_id = init.account_id;
    this.email = email;
    this.subject = init.subject;
    this.person_id = init.person_id;
    this.role = init.role;
    this.status = init.status;
    this.invited_at = init.invited_at;
    this.activated_at = init.activated_at;
    this.last_seen_at = init.last_seen_at;
    this.updated_at = init.updated_at;
  }

  static fromRow(row: AccountRow): Account {
    return new Account({
      account_id: row.account_id,
      email: row.email,
      subject: row.subject,
      person_id: row.person_id,
      role: row.role as AccountRole,
      status: row.status as AccountStatus,
      invited_at: row.invited_at,
      activated_at: row.activated_at,
      last_seen_at: row.last_seen_at,
      updated_at: row.updated_at,
    });
  }

  toJSON(): AccountWire {
    return {
      account_id: this.account_id,
      email: this.email,
      subject: this.subject,
      person_id: this.person_id,
      role: this.role,
      status: this.status,
      invited_at: this.invited_at,
      activated_at: this.activated_at,
      last_seen_at: this.last_seen_at,
      updated_at: this.updated_at,
    };
  }
}
