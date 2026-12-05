-- =====================================================================
-- AI Lead Qualification Agent - starting configuration (seed data)
-- Values are the proposal from the design discussion; Yangpoo reviews them
-- and the admin screen changes them later. Safe to run once on an empty lq schema.
-- =====================================================================
SET search_path = lq, public;

BEGIN;

-- ---------------------------------------------------------------------
-- Data points (what the agent collects)
-- ---------------------------------------------------------------------
INSERT INTO lq.data_point (code, label, dimension, parameter_code, value_type, max_points, is_required, sort_order, extraction_hint) VALUES
 ('highest_qualification','Highest qualification','eligibility',NULL,'choice',0,true,10,'Highest completed qualification: 10th, 12th, diploma, graduate, postgraduate.'),
 ('graduation_pct','Graduation percentage','eligibility',NULL,'number',0,true,20,'Aggregate percentage in graduation; convert CGPA to percentage if given.'),
 ('work_experience_years','Work experience (years)','eligibility',NULL,'number',0,false,30,'Total years of full-time work experience.'),
 ('fee_fit','Fee comfort','budget','B1','choice',70,true,60,'Can the student pay the fee of an eligible programme: full, EMI, loan, cannot afford.'),
 ('funding_source','Funding source','budget','B2','choice',30,false,61,'Who pays: employer, self, family, loan.'),
 ('decision_maker','Who decides','authority','A1','choice',70,true,70,'Who makes the enrolment decision: self, self with family, parents, employer approval.'),
 ('decision_maker_reachable','Decision maker reachable','authority','A2','choice',30,false,71,'Is the decision maker the person talking or willing to join the counsellor call.'),
 ('course_clarity','Course clarity','need','N1','choice',30,true,40,'Has the student named a specific programme and specialisation, only a course type, or is exploring.'),
 ('career_goal','Career goal strength','need','N2','choice',30,true,50,'Classify the goal: clear career goal tied to the course, general upskilling, none.'),
 ('next_step_request','Next-step request','need','N3','choice',40,false,90,'Did the student ask for a counsellor call or application link, or for fees/details.'),
 ('start_intake','Planned start','timeline','T1','choice',100,true,80,'When the student plans to start: map to months until intake.'),
 ('specialisation','Specialisation','profile',NULL,'text',0,false,45,'Specialisation of interest, e.g. Marketing, HR, Finance.'),
 ('preferred_contact_time','Preferred contact time','profile',NULL,'text',0,false,95,'When the student prefers a call, e.g. after 7 pm, weekends.');

-- ---------------------------------------------------------------------
-- Answer options and points
-- ---------------------------------------------------------------------
INSERT INTO lq.answer_option (data_point_id, code, label, points, is_disqualifier, sort_order)
SELECT dp.id, v.code, v.label, v.points, v.disq, v.ord
FROM lq.data_point dp
JOIN (VALUES
 -- Budget B1
 ('fee_fit','full_fee','Can pay the full fee',70,false,1),
 ('fee_fit','emi','Can pay through EMI',60,false,2),
 ('fee_fit','loan','Needs an education loan',35,false,3),
 ('fee_fit','not_answered','Did not answer',20,false,4),
 ('fee_fit','cannot_afford','Cannot afford any eligible programme',0,true,5),
 -- Budget B2
 ('funding_source','employer','Employer sponsors or reimburses',30,false,1),
 ('funding_source','self','Self-funded',25,false,2),
 ('funding_source','family','Family-funded',20,false,3),
 ('funding_source','loan_pending','Loan needed, not yet arranged',10,false,4),
 ('funding_source','unknown','Unknown',5,false,5),
 -- Authority A1
 ('decision_maker','self','Decides alone',70,false,1),
 ('decision_maker','self_with_family','Decides, will consult family',50,false,2),
 ('decision_maker','parents','Parents decide',30,false,3),
 ('decision_maker','employer_pending','Employer approval pending',30,false,4),
 ('decision_maker','unknown','Unknown',15,false,5),
 -- Authority A2
 ('decision_maker_reachable','in_conversation','Decision maker is talking or will join the call',30,false,1),
 ('decision_maker_reachable','reachable_later','Can be reached later',15,false,2),
 ('decision_maker_reachable','not_involved','Not reachable or not involved',0,false,3),
 -- Need N1
 ('course_clarity','programme_and_specialisation','Names programme and specialisation',30,false,1),
 ('course_clarity','course_type_only','Knows course type only',20,false,2),
 ('course_clarity','exploring','Just exploring',10,false,3),
 -- Need N2
 ('career_goal','clear_goal','Clear career goal tied to the course',30,false,1),
 ('career_goal','upskilling','General upskilling',15,false,2),
 ('career_goal','none','No clear goal',5,false,3),
 -- Need N3
 ('next_step_request','callback_or_application','Asked for counsellor call or application link',40,false,1),
 ('next_step_request','fees_or_details','Asked about fees, EMI or details',25,false,2),
 ('next_step_request','none','No request',0,false,3),
 -- Timeline T1 (months to intake)
 ('start_intake','within_3_months','Within 3 months',100,false,1),
 ('start_intake','3_to_6_months','3 to 6 months',70,false,2),
 ('start_intake','6_to_12_months','6 to 12 months',40,false,3),
 ('start_intake','undecided','Undecided',20,false,4),
 ('start_intake','over_12_months','More than 12 months',10,false,5),
 -- Eligibility (no points; checked by the eligibility rules engine)
 ('highest_qualification','10th','10th pass',0,false,1),
 ('highest_qualification','12th','12th pass',0,false,2),
 ('highest_qualification','diploma','Diploma',0,false,3),
 ('highest_qualification','graduate','Graduate',0,false,4),
 ('highest_qualification','postgraduate','Postgraduate',0,false,5)
) AS v(dp_code, code, label, points, disq, ord) ON v.dp_code = dp.code;

-- ---------------------------------------------------------------------
-- Questions (English and Hindi examples; more languages via the admin screen)
-- ---------------------------------------------------------------------
INSERT INTO lq.question (data_point_id, language, channel, question_text, quick_replies)
SELECT dp.id, v.lang, 'any', v.q, v.qr::jsonb
FROM lq.data_point dp
JOIN (VALUES
 ('highest_qualification','en','What is your highest qualification?','["12th","Graduate","Postgraduate","Diploma"]'),
 ('highest_qualification','hi','Aapki highest qualification kya hai?','["12th","Graduate","Postgraduate","Diploma"]'),
 ('graduation_pct','en','Roughly what percentage did you score in graduation?','[]'),
 ('graduation_pct','hi','Graduation mein lagbhag kitne percent aaye the?','[]'),
 ('work_experience_years','en','Are you working currently? How many years of experience do you have?','["Not working","Less than 2 years","2-5 years","5+ years"]'),
 ('course_clarity','en','Which programme and specialisation are you interested in?','[]'),
 ('career_goal','en','What is your main goal with this programme?','["Promotion","Career switch","Degree for a job requirement","Upskilling"]'),
 ('career_goal','hi','Is programme se aapka main goal kya hai?','["Promotion","Career switch","Job ke liye degree","Upskilling"]'),
 ('fee_fit','en','Programmes range from Rs 1.2 to 2.5 lakh, with EMI options. Which range works for you?','["Full fee is fine","EMI works","Need a loan","Too expensive"]'),
 ('fee_fit','hi','Programmes ki fees Rs 1.2 se 2.5 lakh tak hai, EMI bhi available hai. Aapke liye kya theek rahega?','["Full fee theek hai","EMI chalega","Loan chahiye","Bahut mehenga"]'),
 ('funding_source','en','Will you fund this yourself, or will family or your employer help?','["Myself","Family","Employer","Loan"]'),
 ('decision_maker','en','Will you be deciding on this yourself, or with family or your employer?','["Myself","With family","Parents decide","Employer"]'),
 ('decision_maker','hi','Kya yeh decision aap khud lenge, ya family ya employer ke saath?','["Khud","Family ke saath","Parents","Employer"]'),
 ('start_intake','en','When would you like to start: January, July, or later?','["January","July","Later","Not sure"]'),
 ('start_intake','hi','Aap kab start karna chahenge: January, July, ya baad mein?','["January","July","Baad mein","Pata nahi"]'),
 ('next_step_request','en','Would you like a counsellor to call you to go over the details?','["Yes, call me","Send details on WhatsApp","Not now"]'),
 ('preferred_contact_time','en','What time is best for a call?','["Morning","Afternoon","After 7 pm","Weekend"]')
) AS v(dp_code, lang, q, qr) ON v.dp_code = dp.code;

-- ---------------------------------------------------------------------
-- Scoring config v1 (default for all programmes) + engagement + overrides
-- ---------------------------------------------------------------------
INSERT INTO lq.scoring_config (version_label, programme_code, status, weight_budget, weight_authority, weight_need, weight_timeline,
                               engagement_min, engagement_max, hot_min, warm_min, nurture_min, score_band_size, notes, activated_at)
VALUES ('v1', NULL, 'active', 0.25, 0.15, 0.35, 0.25, -15, 10, 75, 50, 25, 5,
        'Initial proposal from design discussion; tune after pilot.', now());

INSERT INTO lq.engagement_rule (config_id, code, description, condition, points)
SELECT c.id, v.code, v.descr, v.cond::jsonb, v.pts
FROM lq.scoring_config c
CROSS JOIN (VALUES
 ('fast_reply','Replied within 1 hour','{"metric":"reply_minutes","op":"lte","value":60}',5),
 ('asked_questions','Asked own questions or stayed on a call over 3 minutes','{"any":[{"metric":"student_questions","op":"gte","value":1},{"metric":"call_seconds","op":"gt","value":180}]}',5),
 ('slow_or_short','Slow (over 48 hours) or one-word replies','{"any":[{"metric":"reply_minutes","op":"gt","value":2880},{"metric":"avg_reply_words","op":"lte","value":2}]}',-5),
 ('negative','Negative tone or unresolved objection','{"any":[{"field":"sentiment","op":"eq","value":"negative"},{"field":"unresolved_objection","op":"eq","value":true}]}',-10),
 ('silent_7_days','No reply for 7 days after an active conversation','{"metric":"days_since_last_inbound","op":"gte","value":7,"lt":14}',-5),
 ('silent_14_days','No reply for 14 days','{"metric":"days_since_last_inbound","op":"gte","value":14}',-10)
) AS v(code, descr, cond, pts)
WHERE c.version_label = 'v1' AND c.programme_code IS NULL;

INSERT INTO lq.override_rule (config_id, code, description, condition, effect, tier, priority)
SELECT c.id, v.code, v.descr, v.cond::jsonb, v.effect, v.tier, v.prio
FROM lq.scoring_config c
CROSS JOIN (VALUES
 ('opt_out','Said stop or not interested: close and do not contact','{"any":[{"field":"sentiment","op":"eq","value":"opt_out"},{"field":"not_interested","op":"eq","value":true}]}','close',NULL,10),
 ('callback_request','Eligible and asked to speak to a counsellor','{"all":[{"field":"eligible","op":"eq","value":true},{"field":"next_step_request","op":"eq","value":"callback_or_application"}]}','min_tier','hot',20),
 ('far_timeline','Planned start more than 12 months away','{"field":"start_intake","op":"eq","value":"over_12_months"}','max_tier','nurture',30),
 ('stale_21_days','No two-way contact for 21 days','{"metric":"days_since_two_way","op":"gte","value":21,"lt":45}','max_tier','warm',40),
 ('stale_45_days','No two-way contact for 45 days','{"metric":"days_since_two_way","op":"gte","value":45}','max_tier','nurture',41)
) AS v(code, descr, cond, effect, tier, prio)
WHERE c.version_label = 'v1' AND c.programme_code IS NULL;

-- ---------------------------------------------------------------------
-- Message templates (drafts: WhatsApp/DLT ids filled after approval)
-- ---------------------------------------------------------------------
INSERT INTO lq.message_template (code, channel, language, subject, body, variables) VALUES
 ('reconnect_d0','whatsapp','en',NULL,'Hi {{first_name}}, this is Yangpoo''s admissions assistant. You''d enquired about {{course}} earlier. The {{intake}} batch is now open. Are you still exploring?','{first_name,course,intake}'),
 ('nudge_d1','whatsapp','en',NULL,'Quick update {{first_name}}: {{offer}} for the {{intake}} batch closes on {{offer_deadline}}. Shall I check if you qualify?','{first_name,offer,intake,offer_deadline}'),
 ('call_d2','voice','en',NULL,'Hello {{first_name}}, I''m calling from Yangpoo about the {{course}} you enquired about. Is this a good time for two minutes?','{first_name,course}'),
 ('compare_d5','email','en','{{first_name}}, your {{course}} options compared','Hi {{first_name}}, here are programmes that match your interest, with fees and EMI options. Talk to a counsellor: {{link}}','{first_name,course,link}'),
 ('final_d7','sms','en',NULL,'Hi {{first_name}}, still interested in {{course}}? Chat with us: {{wa_link}}. Reply STOP to opt out. - Yangpoo','{first_name,course,wa_link}');

-- ---------------------------------------------------------------------
-- Default 7-day cadence
-- ---------------------------------------------------------------------
INSERT INTO lq.cadence (name, description, is_default)
VALUES ('Default 7-day','WhatsApp, WhatsApp nudge, voice call with one retry, email, final SMS. Stops on any reply.', true);

INSERT INTO lq.cadence_step (cadence_id, step_no, day_offset, channel, template_code, window_start, window_end, max_attempts, retry_gap_minutes, condition)
SELECT c.id, v.step, v.day, v.ch, v.tpl, v.ws::time, v.we::time, v.att, v.gap, v.cond::jsonb
FROM lq.cadence c
CROSS JOIN (VALUES
 (1,0,'whatsapp','reconnect_d0','11:00','20:00',1,0,'{"requires":"whatsapp_available"}'),
 (2,1,'whatsapp','nudge_d1','11:00','20:00',1,0,'{"requires":"whatsapp_available"}'),
 (3,2,'voice','call_d2','10:00','19:00',2,360,'{"requires":"phone_valid","skip_if":"crm_unreachable_3x"}'),
 (4,5,'email','compare_d5','09:00','12:00',1,0,'{"requires":"email_valid"}'),
 (5,7,'sms','final_d7','11:00','14:00',1,0,'{"requires":"phone_valid"}')
) AS v(step, day, ch, tpl, ws, we, att, gap, cond)
WHERE c.name = 'Default 7-day';

COMMIT;
