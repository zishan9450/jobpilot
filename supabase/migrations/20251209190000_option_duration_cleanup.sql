-- Drop option captions that later dry runs stored as questions: durations and Attach.

delete from public.pending_questions
where lower(btrim(regexp_replace(replace(replace(question, '✱', ' '), '*', ' '), '\s+', ' ', 'g'))) in (
  'yes',
  'no',
  'male',
  'female',
  'other',
  'others',
  'naukri',
  'prefer not to disclose',
  'not applicable',
  'instahyre',
  'glassdoor',
  'iim jobs',
  'linkedin',
  'type your response',
  'meesho job site',
  '0 to 30 days',
  '30 to 60 days',
  '60 to 90 days',
  'attach'
)
or lower(btrim(regexp_replace(regexp_replace(replace(replace(question, '✱', ' '), '*', ' '), '[^A-Za-z0-9 +<.-]', ' ', 'g'), '\s+', ' ', 'g')))
  ~ '^(below )?<?[0-9]+ ?\+?( (yrs?|years?|days?|months?))?( (to|-) <?[0-9]+ ?\+?( (yrs?|years?|days?|months?))?)?$';

delete from public.pending_questions
where id in (
  select id from (
    select id, row_number() over (partition by user_id, normalized order by created_at, id) as n
    from public.pending_questions
  ) ranked
  where n > 1
);
