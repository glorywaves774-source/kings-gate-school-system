# Longer ID card validity

- **Card dates renew themselves.** The system keeps each card's dates, so reprinting a card gives the same dates. When a card falls due (expired, expiring within a month, or the pupil has moved up a stage) the next print gets new dates automatically. The dashboard shows how many pupil and staff cards are due, and the ID card pages have a **Due for renewal** button that prints only those cards.
- **Staff ID cards** are now valid for **3 years** from the day they are printed (for example printed 5 Dec 2026, valid until 4 Dec 2029).
- **Pupils' ID cards** are valid until **31 July of the year the pupil finishes their current stage**: Kindergarten 2 for Nursery and KG, Basic 6 for primary, Basic 9 (BECE) for JHS. For example a Basic 1 pupil's card printed in 2026/2027 is valid until 31 Jul 2032, a Basic 7 pupil's until 31 Jul 2029. A new card with a new photograph is printed when the pupil moves up a stage. Pupils with no class keep a one-school-year card.

# Matron / Cook role

- New role **Matron / Cook** for the boarding matron and kitchen staff. They see a read-only **Boarders** page (boarding pupils by class, girls and boys, parent's phone, printable), **Inventory & Stores** for food and supplies, the **School Calendar** and **My payslips**; nothing else (no student records, fees, payroll or staff). Administrators, the Proprietor, the Accountant and the Headteacher also see the Boarders page.
- **Give access** suggests Matron / Cook for positions containing matron, cook or caterer.

# Give access to staff without an account

- **User access** now lists **Staff without sign-in access**: Staff & HR records with no account. **Give access** creates the account in one click, with the role and class read from the position (for example "Class Teacher: Nursery"), a username from the name (e.g. obore.comfort) and the phone from the staff record, and links the staff record to it (for My payslips). The system makes the password; nobody types it.
- **Send install link** can now set a new temporary password without sending anything: the message with the password is shown once, to copy or open in WhatsApp.

# Accountant can register new pupils

- The **Accountant** can now register pupils who come for admission (**＋ Register student** on the dashboard and Students page), correct their records with **Edit profile**, and use **Admissions** (applications, enrolling an applicant and admission letters). Bulk import and BECE index numbers stay with the Administrator, Headteacher and Admissions Officer.

# New admission fees

- **Fees → New admission fees** (Administrator, Accountant, Proprietor): set the fees newly admitted pupils pay (admission fee, forms, uniform, books…) for every class on one page, with one amount for all classes or a different amount per class. A table shows, class by class, what a new pupil and a continuing pupil pay for the term and the difference.
- Every fee item now has **Who pays**: all pupils, new admissions only, or continuing pupils only. Items entered before keep counting for all pupils.
- **Generate invoices** bills each pupil the right fees: a pupil pays new-admission fees on the first term they are billed, if they were admitted for that academic year (from 1 May before it starts); after that they pay continuing fees. The result lists who was billed at new-admission fees, and the invoice says "Term fees (new admission)".
- **Bill fees** on a pupil's page bills just that pupil, for example right after admitting them.
- Database: `fee_invoices.new_admission`, added automatically at start-up.

# Version 14.5 - administrators can edit and delete users

- **User access** now has an **Edit** link on every account. The Administrator can change the full name, username, role, assigned class(es) and linked student, and can set a new temporary password (the person must change it at next sign-in).
- The Administrator can **delete** an account from its edit page, after ticking a confirmation box. Records the person created stay, without their name, and the audit log keeps who was deleted.
- Safeguards: you cannot delete your own account or change your own role; the only active Administrator cannot be demoted or deleted; a username must stay unique; if an account owns records that must keep it (for example uploaded documents), deletion is refused and you are told to suspend it instead.
- Only Administrators can edit or delete users. Every edit and deletion is written to the audit log.

# Version 14.4 - subject teachers in one, two or three JHS classes

- On **User access**, the class list now also offers, for Subject Teachers: JHS 1 & JHS 2, JHS 2 & JHS 3, JHS 1 & JHS 3, and JHS 1, JHS 2 & JHS 3. A Subject Teacher sees and edits only the classes chosen.
- A Subject Teacher with no class chosen, and every account created before this version, keeps access to all three JHS classes. Choosing the class list entry for a new Subject Teacher defaults to all three.
- The choice is only accepted for the Subject Teacher role. Class Teachers and other roles work as before.
- The users list shows the classes, for example "JHS 1 & JHS 2".

# Version 14.3 - take passport photos with the camera

- Student and staff photo forms now have a **Take photo with camera** button. Capture, retake or cancel; the picture is attached like a normal upload and is checked and stored the same way (JPEG/PNG/WebP, 5 MB limit, private storage).
- The camera works only on a secure connection (https, or localhost on the same computer) and only for this site; the microphone and location stay blocked. If the camera is missing or permission is refused, a message appears and file upload still works.
- Nothing else changed.

# Version 14.2 - install as an app

- The system can now be installed on phones, tablets and computers from the online address (home-screen icon, own window). See `INSTALL_AS_APP.md`.
- Each school has its own app name, colours and icon.
- Only public files (colours, icons, scripts) are kept on the device. Student, fee and staff pages are never stored; signing in, security and backups are unchanged.
- Shows a friendly offline page when there is no internet.

# Version 14.1 - daily backup by e-mail

- The daily database backup can be e-mailed (default address glorywaves774@gmail.com) as an AES-256 password-protected zip. Needs `BACKUP_EMAIL_TO`, `BACKUP_ZIP_PASSWORD` and the SMTP settings. Integrations page shows status and has a "Send a backup now" button. Adds the `pyzipper` dependency.

# Version 5 - security and reliability pass

- Dependency fix: Pillow upgraded to 13 (earlier versions had many published vulnerabilities); test tools moved to `requirements-dev.txt`.
- Hardening, backups and error pages as listed under "Version 5 hardening" in SECURITY_CHECKLIST.md.
- Code cleaned: unused imports and variables removed, inline scripts replaced by `static/app.js`, tests tidied.

# Version 13 - features brought over from the Fr. Joseph Connolly edition

Everything below was added to the Kings Gate system. Kings Gate keeps its own name, purple look, poster login page and admission/receipt prefix (KGI). 58 automated tests pass.

## Subject teachers
- Subject Teachers can see and enter information for **JHS 1, JHS 2 and JHS 3** (students, attendance, assessments, timetable, report cards, transcripts, reports) without an assigned class. Other classes stay closed to them. Class teachers and general teachers remain limited to their own class.

## Fixed
- The **Users page crashed (HTTP 500)** once a parent account existed. Fixed.
- The menu now scrolls on short screens so every link and Sign out stay reachable.
- The dashboard now also shows **attendance marked today** and **fees collected this month** (fees only for Administrator, Proprietor and Headteacher).

## Added
- **Staff leave** with balances; **payroll** with SSNIT, payslips and a monthly summary.
- **Fee structures**, one-click **invoice generation**, **scholarships**, **refunds**, **fee arrears** (CSV) and a **cashbook**.
- **Academic terms**, configurable **grading scale**, class positions and remarks on report cards, printable **transcripts**.
- **Library** open loans, overdue list with fines and printable notice; **absence alerts**; printable **class timetable**.
- **Admissions** status history and printable offer letter; **backup restore** screen.
- **SMS (Arkesel)**, **email (SMTP)** and **mobile money (Paystack)**: Integrations page, Send messages, Message log, receipt SMS, SMS on absence alerts, parent portal payments with a verified webhook, and a Mobile money list. All off until configured; see INTEGRATIONS_SETUP.md. Tested with simulated providers only.

# Version 12 - assessment and corrections

Found by actually running the application and tests for the first time (earlier versions were only statically checked).

## Defects fixed
- **Dashboard: every class bar showed 0.** SQL used `s.status="Active"`; SQLite reads a double-quoted word as a column name first, and matched `classes.active`. Fixed on the dashboard, Classes page and Reports page (single-quoted literals everywhere).
- **Dashboard accuracy.** Gender now reports active students and includes "Other"; students without a class appear as "Unassigned" so the class chart always adds up to the Active total; admissions trend shows all 12 months (empty months as 0) and ignores future-dated records; the "this month" figure matches the chart.
- **Enrolling an accepted applicant crashed** (broken quotes collapsed the duplicate-check SQL). Fixed.
- **Librarian and Storekeeper were sent to a 403 page** after sign-in and saw a Dashboard link they could not open. Each role now lands on a page it may open.
- **Exports ignored the selected student** (CSV, Excel, PDF). Fixed.
- **Payments could exceed an invoice balance**, which the balance column then hid by clamping to zero. Over-payments are now rejected with the remaining balance shown; the typed purpose is kept in notes.
- Fees page total now also shows the total for the current search.
- Reports: added an Unassigned row, an Other/not-recorded column and a totals row.
- Parent/student portal: attendance and results no longer share one 100-row limit; timetable subject column now reads the correct field.
- Student, payment and register forms keep what was typed after a validation error.
- Duplicate "Export CSV" button removed from the student directory.
- Test suite: `test_40` permanently demoted the shared admin account, causing three later tests to fail with 403. It now uses its own teacher account.

## Pictures
- Login page showed the school poster cropped to a 155px strip. The full poster is now shown uncropped (click to open full size).
- Passport photos are larger (profile 96px, forms 132x160px) and also appear in the student list, dashboard and payment form.

## Fonts and legibility
- Base text 16px; table text 15px; smallest text 12-13px (previously 9-11px in places).
- Pale greys (contrast below 3:1) replaced with #5f5669 or darker (6:1 on white); the sidebar "Change password" link was unreadable purple-on-dark and is now gold.
- Added missing styles for `.filter-bar` and `.narrow`, removed duplicate `.form-grid`/`.form-panel` rules that double-indented forms, added keyboard focus outlines.

## Tests
- 22 tests now pass (`pytest -q`), including regression tests for each defect above.

# Version 11
- Increased interface typography slightly across navigation, page headings, body text, tables, form labels, controls, and supporting text.
- Kept mobile sizing responsive and adjusted compact mobile navigation separately.
- Based on Version 10. No application workflow or database changes.

# Changelog

## 2026-10-29, staged operational expansion
- Reviewed the supplied 29-area master prompt and added a feature-status matrix.
- Added shared-database registers for staff, subjects, attendance, staff attendance, assessments, timetable, admissions, calendar, announcements, library, inventory, finance, procurement, transport, boarding, restricted welfare/health, and document references.
- Added server-side module role checks, class-scoped access for supported teacher workflows, CSV exports, record audit events, input validation, duplicate attendance protection, assessment maximum-score checks, and same-class timetable overlap checks.
- Added responsive module list/form templates, navigation, user guide, administrator guide and test report.
- The release remains a staged build. Runtime tests and production deployment are not verified. See FEATURE_STATUS.md.

## 2026-10-29 audit update
- Added a restricted read-only portal for Parent/Guardian and Student roles.
- Added administrator account creation with an explicit student-record link for portal accounts.
- Portal queries are scoped to the linked student for payments, attendance, results, and class timetable.
- Portal roles are not granted access to staff registers, student directory, health, welfare, finance administration, or user management.
- Added a parent portal access-isolation smoke test. Full runtime tests remain blocked in this build environment because Flask and Werkzeug are not installed and package downloads are unavailable.

## 2026-10-29 follow-up implementation
- Added fee invoice records with amount/discount validation, due dates, invoice listing, balance calculation and invoice-linked payments.
- Added multi-child parent account linking and portal child selection restricted to the linked child list.
- Added basic subject-level academic report-card summaries using default grade bands, with explicit warning to confirm school policy.
- Added accepted-applicant conversion into student records and enrolment history, including duplicate-match checks.
- Added private document upload/download routes with extension validation, an 8 MB limit, random stored filenames and non-public storage.
- Added timetable checks for class, teacher and room overlaps within the same year/term/day.
- Expanded tests for multi-child portal isolation and invoice payment/balance behavior. Runtime tests remain unverified in this environment.
- Added inventory stock movement balance calculations with low/negative stock warnings.
- Added attendance percentage summary by date range.

## Passport photo support
- Added student passport photograph upload on admission and student profile editing.
- Added staff passport photograph upload on staff profile creation and editing.
- Accepts JPEG, PNG and WebP image signatures only, with a 5 MB per-image limit.
- Stores images in private upload storage, outside the public static directory.
- Added authenticated image delivery with student/parent/student-account linkage checks and management-only access to staff photos.
- Added photo previews to student profiles and the staff register.
- Added a database migration for the student photo path. Existing student records remain valid.


## 2026-10-30 Diagnostic fixes
- Corrected student and staff passport image URL/path mismatch that prevented images from being served after upload.
- Tightened image access controls for class-assigned teaching roles and removed accountant access to student passport images.
- Added image decoding, orientation correction, JPEG normalization and image dimension limits.
- Added student and staff passport upload integration tests.

## Version 8.1.0 - Accountant passport photo access
- Granted the Accountant role permission to view verified student passport photographs.
- Granted the Accountant role permission to view verified staff passport photographs.
- Kept parent, student, teacher and other role-specific restrictions unchanged.
- Photograph files remain private and are served only after login and record-reference validation.

## Version 9, faster student and staff record lookup
- Student directory supports name and admission/identification number search, plus a student dropdown for direct selection.
- Staff & HR register supports searching by staff name, staff number, position, department, or record ID, plus a staff dropdown for direct selection.
- Student dropdown respects class-teacher access restrictions.

## Version 10: record lookup scan
- Staff search and dropdown options now include all staff records, not only the newest 500 records.
- Added automated regression tests for student name/admission-number search, student dropdown selection, and staff lookup beyond 500 records.
- Static checks passed. Runtime tests still require the Flask and Werkzeug dependencies.
