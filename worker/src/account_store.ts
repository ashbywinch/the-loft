/** The D1 accounts table: the allowlist, subject binding and person link. */

import { Account, AccountRow } from "./account";
import { D1Database } from "./d1";

const COLUMNS =
  "account_id, email, subject, person_id, role, status, invited_at, activated_at, last_seen_at, updated_at";

export class AccountStore {
  constructor(private readonly db: D1Database) {}

  async byEmail(email: string): Promise<Account | null> {
    const row = await this.db
      .prepare(`SELECT ${COLUMNS} FROM accounts WHERE email = ?`)
      .bind(email.trim().toLowerCase())
      .first<AccountRow>();
    return row ? Account.fromRow(row) : null;
  }

  async byId(accountId: string): Promise<Account | null> {
    const row = await this.db
      .prepare(`SELECT ${COLUMNS} FROM accounts WHERE account_id = ?`)
      .bind(accountId)
      .first<AccountRow>();
    return row ? Account.fromRow(row) : null;
  }

  async bySubject(subject: string): Promise<Account | null> {
    const row = await this.db
      .prepare(`SELECT ${COLUMNS} FROM accounts WHERE subject = ?`)
      .bind(subject)
      .first<AccountRow>();
    return row ? Account.fromRow(row) : null;
  }

  async listSince(since: string | null): Promise<Account[]> {
    const statement = since
      ? this.db
          .prepare(`SELECT ${COLUMNS} FROM accounts WHERE updated_at >= ? ORDER BY updated_at, account_id`)
          .bind(since)
      : this.db.prepare(`SELECT ${COLUMNS} FROM accounts ORDER BY updated_at, account_id`);
    const result = await statement.all<AccountRow>();
    return result.results.map((row) => Account.fromRow(row));
  }

  async insert(account: Account): Promise<Account> {
    await this.db
      .prepare(`INSERT INTO accounts (${COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`)
      .bind(
        account.account_id,
        account.email,
        account.subject,
        account.person_id,
        account.role,
        account.status,
        account.invited_at,
        account.activated_at,
        account.last_seen_at,
        account.updated_at,
      )
      .run();
    return account;
  }

  async linkPerson(accountId: string, personId: string, nowIso: string): Promise<Account | null> {
    await this.db
      .prepare("UPDATE accounts SET person_id = ?, updated_at = ? WHERE account_id = ?")
      .bind(personId, nowIso, accountId)
      .run();
    return this.byId(accountId);
  }

  async recordSignIn(accountId: string, subject: string, nowIso: string): Promise<Account | null> {
    await this.db
      .prepare(
        "UPDATE accounts SET subject = ?, status = 'active', activated_at = COALESCE(activated_at, ?), " +
          "last_seen_at = ?, updated_at = ? WHERE account_id = ?",
      )
      .bind(subject, nowIso, nowIso, nowIso, accountId)
      .run();
    return this.byId(accountId);
  }

  async setStatus(accountId: string, status: string, nowIso: string): Promise<Account | null> {
    await this.db
      .prepare("UPDATE accounts SET status = ?, updated_at = ? WHERE account_id = ?")
      .bind(status, nowIso, accountId)
      .run();
    return this.byId(accountId);
  }
}
