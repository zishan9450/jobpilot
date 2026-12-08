-- Private buckets. Skipped when this database has no Supabase storage schema
-- (the RLS test Postgres). Hosted and `supabase start` both have it.

do $$
begin
  if not exists (select 1 from pg_namespace where nspname = 'storage') then
    return;
  end if;

  insert into storage.buckets (id, name, public, file_size_limit)
  values
    ('resumes', 'resumes', false, 10485760),
    ('documents', 'documents', false, 10485760)
  on conflict (id) do nothing;

  if not exists (
    select 1 from pg_policies
    where schemaname = 'storage' and tablename = 'objects' and policyname = 'resumes_own'
  ) then
    create policy resumes_own on storage.objects
      for all to authenticated
      using (
        bucket_id = 'resumes'
        and (storage.foldername(name))[1] = auth.uid()::text
      )
      with check (
        bucket_id = 'resumes'
        and (storage.foldername(name))[1] = auth.uid()::text
      );
  end if;

  if not exists (
    select 1 from pg_policies
    where schemaname = 'storage' and tablename = 'objects' and policyname = 'documents_own'
  ) then
    create policy documents_own on storage.objects
      for all to authenticated
      using (
        bucket_id = 'documents'
        and (storage.foldername(name))[1] = auth.uid()::text
      )
      with check (
        bucket_id = 'documents'
        and (storage.foldername(name))[1] = auth.uid()::text
      );
  end if;
end $$;
