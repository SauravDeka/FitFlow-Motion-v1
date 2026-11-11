(() => {
  const messagesView = document.getElementById("chat-messages");
  const list = document.getElementById("conversation-list");
  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  const sendButton = document.getElementById("send-message");
  const errorBox = document.getElementById("chat-error");
  const apiBase = document.body.dataset.apiBase;
  const ready = document.querySelector('meta[name="coach-chat-ready"]')?.content === "true";
  let activeConversation = null;
  let sending = false;

  const showError = (message) => {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  };

  const appendInlineMarkdown = (parent, source) => {
    const pattern = /\*\*(.+?)\*\*|\*(.+?)\*|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g;
    let cursor = 0;
    let match;
    while ((match = pattern.exec(source))) {
      parent.append(document.createTextNode(source.slice(cursor, match.index)));
      if (match[1]) {
        const strong = document.createElement("strong");
        strong.textContent = match[1];
        parent.append(strong);
      } else if (match[2]) {
        const emphasis = document.createElement("em");
        emphasis.textContent = match[2];
        parent.append(emphasis);
      } else if (match[3]) {
        const code = document.createElement("code");
        code.textContent = match[3];
        parent.append(code);
      } else {
        const link = document.createElement("a");
        link.href = match[5];
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = match[4];
        parent.append(link);
      }
      cursor = pattern.lastIndex;
    }
    parent.append(document.createTextNode(source.slice(cursor)));
  };

  const appendFormattedContent = (container, content) => {
    const lines = String(content).replace(/\r\n?/g, "\n").split("\n");
    let paragraph = [];
    let list = null;
    const flushParagraph = () => {
      if (!paragraph.length) return;
      const node = document.createElement("p");
      paragraph.forEach((line, index) => {
        if (index) node.append(document.createElement("br"));
        appendInlineMarkdown(node, line);
      });
      container.append(node);
      paragraph = [];
    };
    const closeList = () => { list = null; };
    const isTableDivider = (line) => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
    const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());

    for (let index = 0; index < lines.length; index += 1) {
      const line = lines[index];
      const next = lines[index + 1] || "";
      const trimmed = line.trim();
      if (!trimmed) { flushParagraph(); closeList(); continue; }

      if (trimmed.includes("|") && isTableDivider(next)) {
        flushParagraph(); closeList();
        const headers = cells(line);
        const table = document.createElement("table");
        table.className = "chat-markdown-table";
        const thead = document.createElement("thead");
        const headerRow = document.createElement("tr");
        headers.forEach((value) => {
          const th = document.createElement("th");
          appendInlineMarkdown(th, value);
          headerRow.append(th);
        });
        thead.append(headerRow);
        const tbody = document.createElement("tbody");
        table.append(thead, tbody);
        const wrapper = document.createElement("div");
        wrapper.className = "chat-table-wrap";
        wrapper.append(table);
        container.append(wrapper);
        index += 1;
        while (index + 1 < lines.length && lines[index + 1].trim().includes("|")) {
          index += 1;
          const row = document.createElement("tr");
          cells(lines[index]).forEach((value) => {
            const td = document.createElement("td");
            appendInlineMarkdown(td, value);
            row.append(td);
          });
          tbody.append(row);
        }
        continue;
      }

      const heading = trimmed.match(/^(#{1,3})\s+(.+)$/);
      if (heading) {
        flushParagraph(); closeList();
        const node = document.createElement(`h${heading[1].length + 2}`);
        appendInlineMarkdown(node, heading[2]);
        container.append(node);
        continue;
      }

      const bullet = trimmed.match(/^[-*•]\s+(.+)$/);
      const numbered = trimmed.match(/^\d+[.)]\s+(.+)$/);
      if (bullet || numbered) {
        flushParagraph();
        const desiredTag = numbered ? "ol" : "ul";
        if (!list || list.tagName.toLowerCase() !== desiredTag) {
          closeList();
          list = document.createElement(desiredTag);
          container.append(list);
        }
        const item = document.createElement("li");
        appendInlineMarkdown(item, (bullet || numbered)[1]);
        list.append(item);
        continue;
      }

      closeList();
      paragraph.push(line);
    }
    flushParagraph();
  };

  const addMessage = (role, content, pending = false) => {
    const bubble = document.createElement("article");
    bubble.className = `message ${role === "user" ? "message-user" : "message-coach"}${pending ? " message-pending" : ""}`;
    const label = document.createElement("span");
    label.className = "message-label";
    label.textContent = role === "user" ? "You" : "FitFlow Coach";
    const text = document.createElement("div");
    text.className = "message-text";
    if (pending) text.textContent = content;
    else appendFormattedContent(text, content);
    bubble.append(label, text);
    messagesView.append(bubble);
    messagesView.scrollTop = messagesView.scrollHeight;
    return bubble;
  };

  const showWelcome = () => {
    messagesView.replaceChildren();
    addMessage("assistant", ready
      ? "Hi! I’m FitFlow Coach. Ask me about workouts, recovery, everyday food choices, or healthy habits. What are you working toward?"
      : "The chat is ready, but the Flask app cannot see GROQ_API_KEY. Add it to your .env file, then restart Flask.");
  };

  const refreshConversationList = async () => {
    const response = await fetch(`${apiBase}/conversations`, { credentials: "same-origin" });
    if (!response.ok) throw new Error("Could not load your saved conversations.");
    const data = await response.json();
    list.replaceChildren();
    data.conversations.forEach((conversation) => {
      const row = document.createElement("div");
      row.className = `conversation-row${Number(conversation.id) === Number(activeConversation) ? " active" : ""}`;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "conversation-item";
      button.textContent = conversation.title || "New conversation";
      button.title = conversation.last_message || conversation.title || "Conversation";
      button.addEventListener("click", () => openConversation(conversation.id));
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "delete-conversation";
      remove.textContent = "×";
      remove.setAttribute("aria-label", `Delete conversation: ${conversation.title || "New conversation"}`);
      remove.title = "Delete conversation";
      remove.addEventListener("click", (event) => {
        event.stopPropagation();
        deleteConversation(conversation.id).catch((error) => showError(error.message));
      });
      row.append(button, remove);
      list.append(row);
    });
  };

  const deleteConversation = async (id) => {
    if (!window.confirm("Delete this conversation and all its messages? This cannot be undone.")) return;
    const response = await fetch(`${apiBase}/conversations/${id}`, {
      method: "DELETE",
      credentials: "same-origin",
      headers: { "X-Requested-With": "XMLHttpRequest" },
    });
    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await response.json()
      : null;
    if (!data && (response.status === 404 || response.status === 405)) {
      throw new Error("The running Flask server does not have the delete route yet. Stop it with Ctrl+C, then start the app again and retry.");
    }
    if (!data) {
      throw new Error("The server returned an unexpected page while deleting. Restart Flask and try again.");
    }
    if (!response.ok) throw new Error(data.error || "Could not delete that conversation.");

    const wasActive = Number(id) === Number(activeConversation);
    if (wasActive) {
      activeConversation = null;
      messagesView.replaceChildren();
    }
    await refreshConversationList();
    if (wasActive) {
      const remaining = list.querySelector(".conversation-row .conversation-item");
      if (remaining) remaining.click();
      else await startConversation();
    }
  };

  const openConversation = async (id) => {
    activeConversation = Number(id);
    showError("");
    await refreshConversationList();
    const response = await fetch(`${apiBase}/conversations/${activeConversation}`, { credentials: "same-origin" });
    if (!response.ok) throw new Error("Could not open that conversation.");
    const data = await response.json();
    messagesView.replaceChildren();
    if (!data.messages.length) showWelcome();
    else data.messages.forEach((message) => addMessage(message.role, message.content));
    input.focus();
  };

  const startConversation = async () => {
    showError("");
    const response = await fetch(`${apiBase}/conversations`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    if (!response.ok) throw new Error("Could not start a new conversation.");
    const data = await response.json();
    activeConversation = data.id;
    showWelcome();
    await refreshConversationList();
    input.focus();
  };

  const sendMessage = async () => {
    const text = input.value.trim();
    if (!text || sending || !activeConversation) return;
    if (!ready) {
      showError("GROQ_API_KEY is not available to the Flask app. Check .env, then restart Flask.");
      return;
    }
    sending = true;
    showError("");
    input.value = "";
    input.style.height = "auto";
    addMessage("user", text);
    const pending = addMessage("assistant", "FitFlow Coach is thinking…", true);
    sendButton.disabled = true;
    input.disabled = true;
    try {
      const response = await fetch(`${apiBase}/conversations/${activeConversation}/messages`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" },
        body: JSON.stringify({ message: text }),
      });
      const data = await response.json();
      pending.remove();
      if (!response.ok) throw new Error(data.error || "FitFlow Coach could not reply.");
      addMessage("assistant", data.message.content);
      await refreshConversationList();
    } catch (error) {
      pending.remove();
      input.value = text;
      showError(error.message || "Could not send your message. Please try again.");
      await openConversation(activeConversation).catch(() => {});
    } finally {
      sending = false;
      sendButton.disabled = false;
      input.disabled = false;
      input.focus();
    }
  };

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage();
  });
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 150)}px`;
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  document.getElementById("new-chat").addEventListener("click", () => startConversation().catch((error) => showError(error.message)));
  document.getElementById("new-chat-mobile").addEventListener("click", () => startConversation().catch((error) => showError(error.message)));

  (async () => {
    try {
      const response = await fetch(`${apiBase}/conversations`, { credentials: "same-origin" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Could not load FitFlow Coach.");
      await refreshConversationList();
      const requested = new URLSearchParams(window.location.search).get("conversation");
      const selected = data.conversations.find((item) => String(item.id) === requested) || data.conversations[0];
      if (selected) await openConversation(selected.id);
      else await startConversation();
    } catch (error) {
      showWelcome();
      showError(error.message || "Could not load saved conversations.");
    }
  })();
})();
