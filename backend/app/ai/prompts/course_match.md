---
version: 1
description: Match the course a lead asked about to one programme code, or none (Step 14)
---
A student enquired about this course (free text from a CRM): "$course"

Programmes offered (code: name - other names):
$programmes

Pick the single programme the student most likely means. If none fits, answer with an empty
programme_code. confidence is 0-1.
