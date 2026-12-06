-- Aplicada no projeto Supabase "renomeador-pedidos" (pctxkdtsrsnzcozasgtj).
-- Perfis: quem pode usar o Renomeador (1 por usuário do Supabase Auth)
create table public.perfis (
  id uuid primary key references auth.users(id) on delete cascade,
  usuario text not null unique check (usuario ~ '^[a-z0-9._-]{3,30}$'),
  nome text not null check (length(trim(nome)) between 1 and 80),
  papel text not null default 'usuario' check (papel in ('admin', 'usuario')),
  ativo boolean not null default true,
  criado_em timestamptz not null default now(),
  conectado boolean not null default false,
  visto_em timestamptz,        -- último sinal de vida do programa
  computador text
);

-- Histórico: entradas, saídas e ações do administrador
create table public.acessos (
  id bigint generated always as identity primary key,
  perfil_id uuid references public.perfis(id) on delete set null,
  usuario text not null,
  evento text not null check (evento in ('entrou', 'saiu', 'acesso_retirado', 'acesso_devolvido',
                                          'criado', 'senha_redefinida', 'papel_alterado', 'excluido')),
  computador text,
  feito_por text,
  quando timestamptz not null default now()
);
create index acessos_quando_idx on public.acessos (quando desc);
create index acessos_perfil_idx on public.acessos (perfil_id);

alter table public.perfis enable row level security;
alter table public.acessos enable row level security;

-- (ver migração seguinte: eh_admin foi movida para o schema "interno")
create function public.eh_admin() returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.perfis
                 where id = (select auth.uid()) and papel = 'admin' and ativo);
$$;

create policy "ver o proprio perfil ou admin ve todos" on public.perfis
  for select to authenticated using (id = (select auth.uid()) or (select public.eh_admin()));
create policy "admin ve o historico" on public.acessos
  for select to authenticated using ((select public.eh_admin()));

create function public.registrar_presenca(p_computador text default null, p_entrando boolean default false)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare p public.perfis;
begin
  select * into p from public.perfis where id = (select auth.uid());
  if not found then
    return jsonb_build_object('ok', false, 'motivo', 'sem_perfil');
  end if;
  if not p.ativo then
    update public.perfis set conectado = false where id = p.id;
    return jsonb_build_object('ok', false, 'motivo', 'acesso_retirado');
  end if;
  update public.perfis
     set conectado = true, visto_em = now(), computador = left(coalesce(p_computador, computador), 80)
   where id = p.id;
  if p_entrando then
    insert into public.acessos (perfil_id, usuario, evento, computador)
    values (p.id, p.usuario, 'entrou', left(p_computador, 80));
  end if;
  return jsonb_build_object('ok', true, 'usuario', p.usuario, 'nome', p.nome, 'papel', p.papel);
end $$;

create function public.registrar_saida() returns void
language plpgsql security definer set search_path = '' as $$
declare p public.perfis;
begin
  update public.perfis set conectado = false where id = (select auth.uid()) returning * into p;
  if found then
    insert into public.acessos (perfil_id, usuario, evento, computador)
    values (p.id, p.usuario, 'saiu', p.computador);
  end if;
end $$;

create function public.sistema_configurado() returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select 1 from public.perfis where papel = 'admin');
$$;

revoke execute on function public.eh_admin(), public.registrar_presenca(text, boolean),
  public.registrar_saida(), public.sistema_configurado() from public, anon;
grant execute on function public.eh_admin(), public.registrar_presenca(text, boolean),
  public.registrar_saida() to authenticated;
grant execute on function public.sistema_configurado() to anon, authenticated;
