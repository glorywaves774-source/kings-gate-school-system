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
