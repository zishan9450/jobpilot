-- Extra standing answers, and a cleanup of option labels that were stored as questions.

alter table public.standing_answers
  add column if not exists current_company text not null default '',
  add column if not exists current_title text not null default '',
  add column if not exists work_from_office_ok text not null default '';

delete from public.pending_questions
where lower(regexp_replace(btrim(question), '\s+', ' ', 'g')) in (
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
  '60 to 90 days'
);

delete from public.pending_questions
where id in (
  select id from (
    select id, row_number() over (partition by user_id, normalized order by created_at, id) as n
    from public.pending_questions
  ) ranked
  where n > 1
);
