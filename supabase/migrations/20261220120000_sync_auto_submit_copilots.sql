-- Settings Auto-submit used to update preferences.auto_submit only. The worker
-- reads copilots.apply_mode whenever a copilot is attached, and onboarding
-- seeded that mode as manual_review while auto_submit stayed false. Accounts
-- that later turned Auto-submit on in Settings stayed stuck in manual review.
--
-- Apply this after the web release, or before it. Existing rows are updated in
-- place. No table, grant, or RLS policy changes.

update public.copilots as copilot
set apply_mode = 'full_auto'
from public.preferences as pref
where pref.user_id = copilot.user_id
  and coalesce(pref.auto_submit, false)
  and copilot.apply_mode is distinct from 'full_auto';
