import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { AuditLogEntry, AuthUser, UserRole } from "../types";

export function AccessControlPage() {
  const [users, setUsers] = useState<AuthUser[]>([]);
  const [logs, setLogs] = useState<AuditLogEntry[]>([]);
  const [roles, setRoles] = useState<Record<string, string[]>>({});
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("viewer");
  const [msg, setMsg] = useState("");
  const [msgKind, setMsgKind] = useState<"ok" | "err">("ok");

  const load = () => {
    api.listUsers().then((r) => setUsers(r.users)).catch((e: unknown) => {
      setMsgKind("err");
      setMsg(e instanceof Error ? e.message : "Failed to load users.");
    });
    api.listAuditLogs(40).then((r) => setLogs(r.logs)).catch(() => {});
    api.listRoles().then((r) => setRoles(r.roles)).catch(() => {});
  };

  useEffect(() => {
    load();
  }, []);

  const create = async () => {
    setMsg("");
    try {
      await api.createUser({ username, password, role });
      setUsername("");
      setPassword("");
      setMsgKind("ok");
      setMsg(`Created user '${username}' with role '${role}'.`);
      load();
    } catch (e: unknown) {
      setMsgKind("err");
      setMsg(e instanceof Error ? e.message : "Failed to create user.");
    }
  };

  const changeRole = async (u: AuthUser, nextRole: UserRole) => {
    setMsg("");
    try {
      await api.updateUserRole(u.id, { role: nextRole });
      setMsgKind("ok");
      setMsg(`Updated '${u.username}' role to '${nextRole}'.`);
      load();
    } catch (e: unknown) {
      setMsgKind("err");
      setMsg(e instanceof Error ? e.message : "Role update failed.");
    }
  };

  const toggleActive = async (u: AuthUser) => {
    setMsg("");
    try {
      await api.updateUserRole(u.id, { is_active: !u.is_active });
      load();
    } catch (e: unknown) {
      setMsgKind("err");
      setMsg(e instanceof Error ? e.message : "Status update failed.");
    }
  };

  return (
    <div>
      <header className="page-header">
        <div>
          <div className="page-eyebrow">Admin Only</div>
          <h2>Access Control &amp; RBAC Audit</h2>
          <p className="page-subtitle">
            Manage workspace user accounts, assign roles, inspect permission matrices, and review security audit logs.
          </p>
        </div>
      </header>

      {msg && (
        <div className={`alert ${msgKind}`}>
          <span>{msg}</span>
        </div>
      )}

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Create User Account</h3>
            <p className="card-description">Passwords are stored as salted scrypt hashes and never returned by any endpoint.</p>
          </div>
        </div>
        <div className="grid-3">
          <label>
            Username
            <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="e.g., analyst1" />
          </label>
          <label>
            Password
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Min 6 characters" />
          </label>
          <label>
            Role
            <select value={role} onChange={(e) => setRole(e.target.value as UserRole)}>
              <option value="viewer">viewer</option>
              <option value="researcher">researcher</option>
              <option value="admin">admin</option>
            </select>
          </label>
        </div>
        <div className="btn-row">
          <button className="btn" onClick={create} disabled={!username.trim() || password.length < 6}>
            Create User
          </button>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3>Workspace Users</h3>
          <span className="badge info">{users.length} accounts</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Username</th>
                <th>Role</th>
                <th>Status</th>
                <th>Change Role</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="cell-text"><code>{u.username}</code></td>
                  <td><span className={`badge role-${u.role}`}>{u.role}</span></td>
                  <td>
                    <span className={`badge ${u.is_active ? "ok" : "err"}`}>
                      {u.is_active ? "Active" : "Disabled"}
                    </span>
                  </td>
                  <td>
                    <select
                      value={u.role}
                      style={{ width: "auto", marginTop: 0, padding: "5px 9px" }}
                      onChange={(e) => changeRole(u, e.target.value as UserRole)}
                    >
                      <option value="admin">admin</option>
                      <option value="researcher">researcher</option>
                      <option value="viewer">viewer</option>
                    </select>
                  </td>
                  <td>
                    <button className={`btn sm ${u.is_active ? "danger" : "secondary"}`} onClick={() => toggleActive(u)}>
                      {u.is_active ? "Disable" : "Enable"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3>Role Permission Matrix</h3>
        </div>
        <div className="grid-3">
          {Object.entries(roles).map(([rName, perms]) => (
            <div key={rName} className="task-guide-item">
              <span className={`badge role-${rName}`}>{rName}</span>
              <div className="pill-list" style={{ marginTop: 10 }}>
                {perms.map((p) => (
                  <code key={p} style={{ fontSize: "0.72rem" }}>{p}</code>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3>Security Audit Log</h3>
          <span className="badge info">{logs.length} events</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Actor</th>
                <th>Role</th>
                <th>Action</th>
                <th>Resource</th>
                <th>Outcome</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((l) => (
                <tr key={l.id}>
                  <td><code>{l.actor_username}</code></td>
                  <td><span className={`badge role-${l.actor_role}`}>{l.actor_role}</span></td>
                  <td><code>{l.action}</code></td>
                  <td className="cell-text">{l.resource}</td>
                  <td>
                    <span className={`badge ${l.allowed ? "ok" : "err"}`}>
                      {l.status_code} {l.allowed ? "Allowed" : "Denied"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
