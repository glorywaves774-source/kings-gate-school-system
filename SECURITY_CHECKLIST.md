# Security and release checklist

The following controls exist in the current code: password hashing, CSRF token checks on POST requests, a per-username sign-in lockout, HTTP-only and SameSite session cookies, optional Secure cookies, password rotation for new accounts, role decorators on protected routes, class scoping for class/subject teachers, no-store cache headers on authenticated responses, basic audit logging, and a database uniqueness constraint on admission numbers.

These controls are not a substitute for independent security review. Before real student data is entered:

- Install dependencies and run `pytest -q` in a clean environment.
- Test direct URL access for every role, including disabled and suspended users.
- Verify reverse proxy HTTPS settings and set `COOKIE_SECURE=1`.
- Set `APP_ENV=production` and a persistent random `SECRET_KEY`.
- Confirm the database file and backup downloads are protected by OS permissions.
- Configure encrypted off-site backups and test a restore to a separate database.
- Verify every report/export includes only the permitted records and fields for the signed-in role.
- Complete parent/child and student/account linking before creating parent or student portal accounts.
- Complete privacy, data-retention, safeguarding, and operational sign-off with school leadership.
