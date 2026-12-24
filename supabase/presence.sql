create table if not exists public.presence (
    install_id text primary key,
    first_seen timestamptz not null default now(),
    last_seen timestamptz not null default now()
);

alter table public.presence enable row level security;

create or replace function public.heartbeat(p_install_id text)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
    if p_install_id is null or length(p_install_id) < 16 or length(p_install_id) > 64 then
        raise exception 'bad install id';
    end if;

    insert into public.presence (install_id, first_seen, last_seen)
    values (p_install_id, now(), now())
    on conflict (install_id) do update
        set last_seen = now();
end;
$$;

create or replace function public.presence_stats()
returns table (online bigint, total bigint)
language sql
security definer
set search_path = public
as $$
    select
        count(*) filter (where last_seen > now() - interval '150 seconds') as online,
        count(*) as total
    from public.presence;
$$;

revoke all on table public.presence from anon, authenticated;
revoke all on function public.heartbeat(text) from public;
revoke all on function public.presence_stats() from public;
grant execute on function public.heartbeat(text) to anon;
grant execute on function public.presence_stats() to anon;
