// admin-usuarios: ações do administrador do Renomeador de Pedidos.
// Roda no servidor do Supabase, onde fica a chave de serviço (que NUNCA vai no .exe).
// Toda ação confere se quem pediu é um administrador ativo.
//
// Ações (POST JSON {"acao": ..., ...}):
//   primeiro_admin   {nome, usuario, senha}   só funciona enquanto não existe nenhum administrador
//   criar            {nome, usuario, senha, papel}
//   retirar          {id}        tira o acesso (o programa da pessoa trava em até 1 minuto)
//   devolver         {id}
//   redefinir_senha  {id, senha}
//   alterar_papel    {id, papel}
//   excluir          {id}
import { createClient } from "npm:@supabase/supabase-js@2";

const DOMINIO = "usuarios.renomeador.invalid"; // e-mail interno; nunca recebe mensagens
const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type",
};

const admin = createClient(
  Deno.env.get("SUPABASE_URL")!,
  Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
  { auth: { persistSession: false, autoRefreshToken: false } },
);

function resposta(corpo: unknown, status = 200) {
  return new Response(JSON.stringify(corpo), {
    status,
    headers: { ...CORS, "Content-Type": "application/json" },
  });
}
const erro = (mensagem: string, status = 400) => resposta({ ok: false, erro: mensagem }, status);

function limparUsuario(texto: unknown): string {
  return String(texto ?? "").normalize("NFKD").replace(/[̀-ͯ]/g, "")
    .trim().toLowerCase().replace(/\s+/g, ".");
}
function validar(nome: unknown, usuario: string, senha: unknown): string | null {
  if (!String(nome ?? "").trim()) return "Informe o nome.";
  if (!/^[a-z0-9._-]{3,30}$/.test(usuario)) {
    return "O usuário deve ter de 3 a 30 caracteres: letras, números, ponto, hífen ou _.";
  }
  if (senha !== undefined && String(senha).length < 8) return "A senha deve ter pelo menos 8 caracteres.";
  return null;
}

async function registrar(perfil_id: string | null, usuario: string, evento: string, feito_por: string) {
  await admin.from("acessos").insert({ perfil_id, usuario, evento, feito_por });
}

async function criarUsuario(nome: string, usuario: string, senha: string, papel: string, feito_por: string) {
  const { data: existe } = await admin.from("perfis").select("id").eq("usuario", usuario).maybeSingle();
  if (existe) return erro("Já existe um usuário com esse nome de acesso.");
  const { data, error } = await admin.auth.admin.createUser({
    email: `${usuario}@${DOMINIO}`,
    password: senha,
    email_confirm: true,
    user_metadata: { nome },
  });
  if (error || !data.user) return erro(`Não foi possível criar: ${error?.message ?? "erro desconhecido"}`);
  const { error: e2 } = await admin.from("perfis").insert({
    id: data.user.id, usuario, nome: nome.trim(), papel,
  });
  if (e2) {
    await admin.auth.admin.deleteUser(data.user.id); // não deixa conta sem perfil
    return erro(`Não foi possível criar o perfil: ${e2.message}`);
  }
  await registrar(data.user.id, usuario, "criado", feito_por);
  return resposta({ ok: true, id: data.user.id });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return erro("Use POST.", 405);

  let corpo: Record<string, unknown>;
  try {
    corpo = await req.json();
  } catch {
    return erro("Pedido inválido.");
  }
  const acao = String(corpo.acao ?? "");

  // ---- Primeiro acesso: cria o administrador inicial (só se ainda não houver nenhum)
  if (acao === "primeiro_admin") {
    const { count } = await admin.from("perfis").select("id", { count: "exact", head: true })
      .eq("papel", "admin");
    if ((count ?? 0) > 0) return erro("O sistema já tem administrador. Entre com usuário e senha.", 409);
    const usuario = limparUsuario(corpo.usuario);
    const problema = validar(corpo.nome, usuario, corpo.senha);
    if (problema) return erro(problema);
    return await criarUsuario(String(corpo.nome), usuario, String(corpo.senha), "admin", usuario);
  }

  // ---- Demais ações: precisa ser administrador logado
  const token = (req.headers.get("Authorization") ?? "").replace(/^Bearer\s+/i, "");
  const { data: quem } = await admin.auth.getUser(token);
  if (!quem?.user) return erro("Faça login novamente.", 401);
  const { data: eu } = await admin.from("perfis").select("id, usuario, papel, ativo")
    .eq("id", quem.user.id).maybeSingle();
  if (!eu || eu.papel !== "admin" || !eu.ativo) return erro("Somente administradores podem fazer isso.", 403);

  if (acao === "criar") {
    const usuario = limparUsuario(corpo.usuario);
    const problema = validar(corpo.nome, usuario, corpo.senha);
    if (problema) return erro(problema);
    const papel = corpo.papel === "admin" ? "admin" : "usuario";
    return await criarUsuario(String(corpo.nome), usuario, String(corpo.senha), papel, eu.usuario);
  }

  const id = String(corpo.id ?? "");
  const { data: alvo } = await admin.from("perfis").select("id, usuario, papel, ativo").eq("id", id)
    .maybeSingle();
  if (!alvo) return erro("Usuário não encontrado.", 404);
  const ehEuMesmo = alvo.id === eu.id;

  // Quantos administradores ativos existem (para nunca ficar sem nenhum)
  const { count: admins } = await admin.from("perfis").select("id", { count: "exact", head: true })
    .eq("papel", "admin").eq("ativo", true);
  const ultimoAdmin = alvo.papel === "admin" && alvo.ativo && (admins ?? 0) <= 1;

  switch (acao) {
    case "retirar": {
      if (ehEuMesmo) return erro("Você não pode retirar o seu próprio acesso.");
      if (ultimoAdmin) return erro("Este é o único administrador ativo.");
      await admin.from("perfis").update({ ativo: false, conectado: false }).eq("id", id);
      await admin.auth.admin.updateUserById(id, { ban_duration: "876000h" }); // bloqueia novos logins
      await registrar(id, alvo.usuario, "acesso_retirado", eu.usuario);
      return resposta({ ok: true });
    }
    case "devolver": {
      await admin.auth.admin.updateUserById(id, { ban_duration: "none" });
      await admin.from("perfis").update({ ativo: true }).eq("id", id);
      await registrar(id, alvo.usuario, "acesso_devolvido", eu.usuario);
      return resposta({ ok: true });
    }
    case "redefinir_senha": {
      const senha = String(corpo.senha ?? "");
      if (senha.length < 8) return erro("A senha deve ter pelo menos 8 caracteres.");
      const { error } = await admin.auth.admin.updateUserById(id, { password: senha });
      if (error) return erro(`Não foi possível trocar a senha: ${error.message}`);
      await registrar(id, alvo.usuario, "senha_redefinida", eu.usuario);
      return resposta({ ok: true });
    }
    case "alterar_papel": {
      const papel = corpo.papel === "admin" ? "admin" : "usuario";
      if (papel === "usuario" && ehEuMesmo) return erro("Você não pode tirar o seu próprio acesso de administrador.");
      if (papel === "usuario" && ultimoAdmin) return erro("Este é o único administrador ativo.");
      await admin.from("perfis").update({ papel }).eq("id", id);
      await registrar(id, alvo.usuario, "papel_alterado", eu.usuario);
      return resposta({ ok: true });
    }
    case "excluir": {
      if (ehEuMesmo) return erro("Você não pode excluir a si mesmo.");
      if (ultimoAdmin) return erro("Este é o único administrador ativo.");
      await registrar(null, alvo.usuario, "excluido", eu.usuario);
      const { error } = await admin.auth.admin.deleteUser(id); // o perfil sai junto (cascade)
      if (error) return erro(`Não foi possível excluir: ${error.message}`);
      return resposta({ ok: true });
    }
    default:
      return erro("Ação desconhecida.");
  }
});
