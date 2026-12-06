-- eh_admin sai da API pública (só as regras de segurança usam)
create schema if not exists interno;
revoke all on schema interno from public, anon;
grant usage on schema interno to authenticated;
alter function public.eh_admin() set schema interno;
revoke execute on function interno.eh_admin() from public, anon;
grant execute on function interno.eh_admin() to authenticated;

-- Painel do administrador: "online" calculado pelo relógio do servidor
create or replace function public.painel_usuarios()
returns table (id uuid, usuario text, nome text, papel text, ativo boolean, online boolean,
               visto_em timestamptz, computador text, criado_em timestamptz)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not interno.eh_admin() then
    raise exception 'Somente administradores' using errcode = '42501';
  end if;
  return query
    select p.id, p.usuario, p.nome, p.papel, p.ativo,
           (p.ativo and p.conectado and p.visto_em > now() - interval '3 minutes') as online,
           p.visto_em, p.computador, p.criado_em
      from public.perfis p
     order by (p.ativo and p.conectado and p.visto_em > now() - interval '3 minutes') desc, p.nome;
end $$;

create or replace function public.historico_acessos(p_limite int default 200)
returns table (quando timestamptz, usuario text, evento text, computador text, feito_por text)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not interno.eh_admin() then
    raise exception 'Somente administradores' using errcode = '42501';
  end if;
  return query
    select a.quando, a.usuario, a.evento, a.computador, a.feito_por
      from public.acessos a order by a.quando desc limit least(greatest(p_limite, 1), 1000);
end $$;

revoke execute on function public.painel_usuarios(), public.historico_acessos(int) from public, anon;
grant execute on function public.painel_usuarios(), public.historico_acessos(int) to authenticated;
