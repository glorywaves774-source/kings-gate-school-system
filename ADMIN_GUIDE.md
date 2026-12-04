# Administrator guide

## Initial setup
1. Install Python 3.10 or newer and the requirements in requirements.txt.
2. Set a unique random SECRET_KEY in the environment. In production, set APP_ENV=production and use HTTPS with COOKIE_SECURE=1.
3. Run the application locally and sign in with the initial account shown in README.md.
4. Change the initial password immediately.
5. Create named staff accounts from User access. Assign only the role required for each person's duties. Set an assigned class for class teachers. Subject teachers automatically work in JHS 1, JHS 2 and JHS 3, so they need no assigned class.
6. Confirm the school class list and inspect the school branding.
7. Create synthetic test records before importing any real data.

## Super Admin

The Super Admin is the top account. It can do everything an Administrator can, and it is the only role that can:

- create Administrator and Super Admin accounts, or promote someone to either role;
- edit, reset the password of, suspend or delete an Administrator or Super Admin account.

Ordinary Administrators can still manage every other account and can edit their own name and username.

The Super Admin is invisible to everyone else, including other Administrators, the Proprietor and the Headteacher: Super Admin accounts are not listed under User access, cannot be opened, and anything a Super Admin records shows "School office" as the person responsible. Only the Super Admin can see the audit log (everything every user, including Administrators, has done), download a database backup or restore one. Automatic emailed backups continue as before.

When the system starts and no active Super Admin exists, it promotes one active Administrator automatically: the account named in the `SUPER_ADMIN_USERNAME` setting if set, otherwise the initial `admin` account, otherwise the oldest Administrator. The last active Super Admin cannot be demoted, suspended or deleted. To add another Super Admin, sign in as a Super Admin, open **User access** and choose the **Super Admin** role.

## Backups
The Administrator can download a SQL dump from Database backup. Store it securely, restrict access and test restoration into a separate database. This is a manual backup function. It does not provide scheduled or off-site encrypted backup.

## Security administration
- Do not share staff accounts.
- Suspend accounts promptly when staff leave.
- Review the audit log.
- Use a long random SECRET_KEY and never publish it.
- Keep the database and backups outside public web directories.
- Do not expose Flask's development server to the public internet.
- Use a production WSGI server, HTTPS reverse proxy, restricted filesystem permissions, monitoring and encrypted off-site backups before launch.
- Do not enable parent/student accounts until verified record linking and portal isolation are implemented.
- Do not connect payment or messaging providers without official credentials and end-to-end testing.

## Before school launch
Run `pytest -q`, resolve every test failure, and test all roles by trying both allowed and forbidden actions. Verify exports, backups and restoration. Ask school leadership to approve data protection, retention, safeguarding and financial procedures. Complete the outstanding items in FEATURE_STATUS.md before relying on the system for official results, balances, sensitive records or external notifications.

## Version 3 quick guide
- **Charge fees for a term:** Fee structures (add the items for a class, year and term) then Generate invoices. Add Scholarships first if a student has a discount. Record payments against the invoice number; Fee arrears shows who owes.
- **Pay staff:** Payroll, add one record per person per month (SSNIT is worked out for you; enter PAYE yourself), then open the payslip. Check the rates in your settings against current Ghana rules.
- **Staff leave:** Staff leave to record a request and decision; Leave balances shows days used and remaining.
- **Terms and grading:** Academic terms (mark one Current) and Grading scale (one record per grade) before printing report cards.
- **Restore a backup:** download a backup first, then Restore backup. The current data is saved as a safety copy on the server before it is replaced, and everyone is signed out.

## Working offline

The system keeps working when the internet drops.

- **Your pages are downloaded automatically.** A few seconds after you sign in online, the device quietly downloads every page in your menu, the "add new" forms (attendance, marks, conduct, lab sessions, new pupil), each pupil's profile and, for fee staff, each pupil's payment form. This repeats every 20 minutes while online, so offline copies stay recent. Only pages your account may open are downloaded. A page that was never downloaded shows "You are offline".
- **Before relying on it:** open the system online on that device once after an update, wait about half a minute, then it is ready for offline use. Phones with Data Saver on skip the automatic download (pages you open are still kept).
- **Changes made offline** (registering, editing, attendance, marks, payments, lab sessions and so on) are kept on the device. The page says "Saved on this device".
- **Syncing is automatic** as soon as the connection returns, in the order the changes were made. A banner shows "Synced: N changes". Each change is saved only once, even if the connection drops mid-sync.
- If the sign-in has expired, the banner asks you to **sign in to send** the waiting changes. Changes are only ever sent under the account that made them; another person signing in on the same device sees how many are waiting but cannot send them.
- If the school system refuses a change (for example a duplicate class name), the banner lists it with the reason so it can be re-entered.
- **Signing out deletes** that person's saved pages from the device.
- Some actions always need the internet and are never queued: signing in and out, backups, importing students, sending SMS/email, and mobile money payments.
