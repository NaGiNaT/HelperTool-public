export default {
  async fetch(request, env) {
    if (request.method === "GET") {
      return new Response("helpertool");
    }
    if (request.method !== "POST") {
      return new Response("method", { status: 405 });
    }

    const secret = env.APP_SECRET || "";
    const header = request.headers.get("Authorization") || "";
    if (!secret || header !== `Bearer ${secret}`) {
      return new Response("unauthorized", { status: 401 });
    }

    try {
      const job = await readJob(request);
      if (!job) {
        return new Response("bad request", { status: 400 });
      }
      if (job.action === "tg_log") {
        await sendTelegramLog(env, job.text);
        return Response.json({ ok: true });
      }
      if (job.action === "vk_upload_server") {
        const server = await vkCall(env, "photos.getMessagesUploadServer", { peer_id: job.peerId });
        if (!server?.upload_url) {
          throw new VkError("photos.getMessagesUploadServer");
        }
        return Response.json({ ok: true, upload_url: server.upload_url });
      }
      if (job.action === "vk_message") {
        await sendVk(env, job);
        return Response.json({ ok: true });
      }
      return new Response("unknown action", { status: 400 });
    } catch (error) {
      if (error instanceof VkError) {
        return Response.json({ ok: false, stage: error.stage, vk_code: error.code },
          { status: error.status });
      }
      // Never forward exception text, upload URLs or upstream request parameters.
      return Response.json({ ok: false }, { status: 502 });
    }
  },
};

async function readJob(request) {
  const body = await request.json();
  // Older clients omit random_id. New clients keep one ID across all retries.
  const randomId = body.random_id ?? (1 + Math.floor(Math.random() * 2147483647));
  if (!Number.isInteger(randomId) || randomId <= 0 || randomId > 2147483647) {
    return null;
  }
  const hasUpload = ["uploaded_photo", "uploaded_server", "uploaded_hash"].some(k => k in body);
  if (hasUpload && (!body.uploaded_photo || body.uploaded_photo === "[]" ||
      !body.uploaded_hash || !/^\d+$/.test(String(body.uploaded_server)))) {
    return null;
  }
  const uploaded = body.uploaded_photo
    ? {
        photo: String(body.uploaded_photo),
        server: String(body.uploaded_server),
        hash: String(body.uploaded_hash || ""),
      }
    : null;
  return {
    action: String(body.action || ""),
    text: String(body.text || ""),
    peerId: String(body.peer_id || ""),
    randomId,
    uploaded,
  };
}

async function sendTelegramLog(env, text) {
  const response = await fetch(
    `https://api.telegram.org/bot${env.TELEGRAM_REDIR_BOT_TOKEN}/sendMessage`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chat_id: env.LOG_CHAT_ID,
        text,
        parse_mode: "HTML",
      }),
    }
  );
  const data = await response.json();
  if (!data.ok) {
    throw new Error("telegram log failed");
  }
}

async function sendVk(env, {peerId, text, uploaded, randomId}) {
  const attachment = uploaded ? await saveVkPhoto(env, uploaded) : "";
  const messageId = await vkCall(env, "messages.send", {
    peer_id: peerId,
    random_id: String(randomId),
    message: text,
    attachment,
  });
  if (!Number.isInteger(messageId) || messageId <= 0) {
    throw new VkError("messages.send");
  }
}

async function saveVkPhoto(env, uploaded) {
  const saved = await vkCall(env, "photos.saveMessagesPhoto", {
    photo: uploaded.photo,
    server: uploaded.server,
    hash: uploaded.hash,
  });
  const photo = saved?.[0];
  if (!photo?.owner_id || !photo.id) {
    throw new VkError("photos.saveMessagesPhoto", 0, 409);
  }
  return `photo${photo.owner_id}_${photo.id}`;
}

class VkError extends Error {
  constructor(stage, code = 0, status = 502) {
    super(stage);
    this.stage = stage;
    this.code = code;
    this.status = status;
  }
}

async function vkCall(env, method, fields) {
  const body = new URLSearchParams({
    access_token: env.VK_TOKEN,
    v: "5.199",
  });
  for (const [key, value] of Object.entries(fields)) {
    if (value) {
      body.set(key, value);
    }
  }
  let data;
  try {
    const response = await fetch(`https://api.vk.com/method/${method}`, {
      method: "POST", body, signal: AbortSignal.timeout(12000),
    });
    if (!response.ok) {
      throw new VkError(method, 0, response.status === 429 ? 429 : 502);
    }
    data = await response.json();
  } catch (error) {
    throw error instanceof VkError ? error : new VkError(method);
  }
  if (data?.error) {
    const code = Number(data.error.error_code) || 0;
    const expired = method === "photos.saveMessagesPhoto" && [100, 121, 129].includes(code);
    const status = expired ? 409 : [6, 9, 29].includes(code) ? 429 :
      [1, 10].includes(code) ? 502 : 400;
    throw new VkError(method, code, status);
  }
  return data?.response;
}
