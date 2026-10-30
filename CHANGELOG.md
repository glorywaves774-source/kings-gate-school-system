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
