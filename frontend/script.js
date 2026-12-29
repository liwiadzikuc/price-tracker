const API = window.APP_CONFIG.apiUrl;  // z config.js
const TOKEN_KEY = "token";

document.addEventListener("DOMContentLoaded", () => {
    localStorage.removeItem("user_id"); // pozostalosc po starej wersji (logowanie bez tokenu)
    updateUI();
    if (isLoggedIn()) loadProducts();

    document.getElementById("productForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        addProduct();
    });

    const editForm = document.getElementById("editForm");
    if (editForm) {
        editForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            editProduct();
        });
    }
    document.getElementById("login-form")?.addEventListener("submit", (e) => {
        e.preventDefault();
        login();
    });

    document.getElementById("register-form")?.addEventListener("submit", (e) => {
        e.preventDefault();
        register();
    });

    document.getElementById("verify-form")?.addEventListener("submit", (e) => {
        e.preventDefault();
        verifyCode();
    });

    document.getElementById("forgot-password-btn").addEventListener("click", showReset);
    document.getElementById("reset-back-btn").addEventListener("click", hideReset);
    document.getElementById("reset-request-form").addEventListener("submit", (e) => {
        e.preventDefault();
        requestPasswordReset();
    });
    document.getElementById("reset-confirm-form").addEventListener("submit", (e) => {
        e.preventDefault();
        confirmPasswordReset();
    });

});

// ---------- bledy z API ----------
function errorText(data) {
    const detail = data && data.detail;
    if (Array.isArray(detail)) {
        return detail.map(e => {
            const field = e.loc ? e.loc[e.loc.length - 1] : "";
            const msg = String(e.msg).replace(/^Value error, /, "");
            return field && field !== "body" ? `${field}: ${msg}` : msg;
        }).join("\n");
    }
    return detail || "Nieznany błąd";
}

async function readError(res) {
    try {
        return errorText(await res.json());
    } catch {
        return `HTTP ${res.status}`;
    }
}

// ---------- sesja ----------

function isLoggedIn() {
    return Boolean(localStorage.getItem(TOKEN_KEY));
}

function clearSession() {
    localStorage.removeItem(TOKEN_KEY);
}

/**
 * fetch do API z tokenem sesji. Przy 401 (brak/wygasly token) wylogowuje i zwraca null.
 */
async function authFetch(path, options = {}) {
    const headers = { ...(options.headers || {}), Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY)}` };
    if (options.body) headers["Content-Type"] = "application/json";

    const res = await fetch(`${API}${path}`, { ...options, headers });
    if (res.status === 401) {
        clearSession();
        updateUI();
        alert("Sesja wygasła. Zaloguj się ponownie.");
        return null;
    }
    return res;
}

function updateUI() {
    if (isLoggedIn()) {
        document.getElementById("logged-in").style.display = "block";
        document.getElementById("not-logged-in").style.display = "none";
        document.getElementById("verify").style.display = "none";
        document.getElementById("reset").style.display = "none";
    } else {
        document.getElementById("logged-in").style.display = "none";
        document.getElementById("verify").style.display = "none";
        document.getElementById("reset").style.display = "none";
        document.getElementById("not-logged-in").style.display = "block";
    }
}

// ---------- konto ----------

async function login() {
    const email = document.getElementById("login-email").value;
    const password = document.getElementById("login-password").value;

    const res = await fetch(`${API}/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password })
    });

    const data = await res.json();

    if (res.ok) {
        localStorage.setItem(TOKEN_KEY, data.access_token);
        alert("Zalogowano!");
        document.getElementById("login-email").value = "";
        document.getElementById("login-password").value = "";
        updateUI();
        loadProducts();
    } else if (data.detail === "Account not verified") {
        alert("Konto nie jest jeszcze zweryfikowane. Wpisz kod z maila albo wyślij nowy.");
        showVerify(email, password);
    } else if (res.status === 429 || res.status === 422) {
        alert(errorText(data));  // blokada po zbyt wielu probach albo zly format danych
    } else {
        alert("Błędny login lub hasło");
    }
}

function showVerify(email, password = "") {
    document.getElementById("verify-email").value = email;
    document.getElementById("verify-password").value = password;
    document.getElementById("login").style.display = "none";
    document.getElementById("verify").style.display = "block";
}

async function resendCode() {
    const email = document.getElementById("verify-email").value;
    if (!email) return alert("Wpisz adres e-mail.");

    const res = await fetch(`${API}/resend-code`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email })
    });
    const data = await res.json();

    alert(res.ok ? data.message : "Błąd: " + errorText(data));
}

// ---------- reset hasla ----------

function showReset() {
    // adres z formularza logowania, jesli juz go wpisano
    document.getElementById("reset-email").value = document.getElementById("login-email").value;
    document.getElementById("not-logged-in").style.display = "none";
    document.getElementById("reset").style.display = "block";
}

function hideReset() {
    document.getElementById("reset-code").value = "";
    document.getElementById("reset-password").value = "";
    document.getElementById("reset").style.display = "none";
    document.getElementById("not-logged-in").style.display = "block";
}

async function requestPasswordReset() {
    const email = document.getElementById("reset-email").value;

    const res = await fetch(`${API}/password-reset/request`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email })
    });
    const data = await res.json();

    alert(res.ok ? data.message : "Błąd: " + errorText(data));
}

async function confirmPasswordReset() {
    const email = document.getElementById("reset-email").value;
    if (!email) return alert("Wpisz adres e-mail w kroku 1.");
    const code = document.getElementById("reset-code").value;
    const new_password = document.getElementById("reset-password").value;

    const res = await fetch(`${API}/password-reset/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, code, new_password })
    });
    const data = await res.json();

    if (res.ok) {
        alert(data.message);
        hideReset();
        document.getElementById("login-email").value = email;
        document.getElementById("login-password").value = "";
    } else {
        alert("Błąd: " + errorText(data));
    }
}

// ---------- rejestracja ----------

async function register() {
    const email = document.getElementById("reg-email").value;
    const password = document.getElementById("reg-password").value;

    const res = await fetch(`${API}/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password })
    });

    const data = await res.json();

    if (res.ok) {
        alert(data.message);
        document.getElementById("reg-email").value = "";
        document.getElementById("reg-password").value = "";
        showVerify(email, password);
    } else {
        alert("Błąd rejestracji:\n" + errorText(data));
    }
}

async function verifyCode() {
    const email = document.getElementById("verify-email").value;
    const code = document.getElementById("verify-code").value;
    const password = document.getElementById("verify-password").value;

    const res = await fetch(`${API}/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, code, password })
    });

    const data = await res.json();

    if (res.ok) {
        alert("Konto aktywowane! Możesz się zalogować.");
        document.getElementById("verify-email").value = "";
        document.getElementById("verify-code").value = "";
        document.getElementById("verify-password").value = "";
        document.getElementById("not-logged-in").style.display = "block";
        document.getElementById("verify").style.display = "none";
    } else {
        alert("Błąd: " + errorText(data));
    }
}

async function logout() {
    if (isLoggedIn()) {
        // token przestaje dzialac takze po stronie serwera; blad sieci nie blokuje wylogowania lokalnie
        await fetch(`${API}/logout`, {
            method: "POST",
            headers: { Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY)}` }
        }).catch(() => {});
    }
    clearSession();
    alert("Wylogowano!");
    document.getElementById("login-email").value = "";
    document.getElementById("login-password").value = "";
    document.getElementById("reg-email").value = "";
    document.getElementById("reg-password").value = "";
    document.getElementById("verify-email").value = "";
    document.getElementById("verify-code").value = "";
    document.getElementById("verify-password").value = "";
    document.getElementById("productsTable").replaceChildren();

    updateUI();
}

// ---------- produkty ----------

/** Tylko adresy http(s) - "javascript:..." w linku wykonalby kod po kliknieciu. */
function safeUrl(url) {
    try {
        const parsed = new URL(url);
        return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
    } catch {
        return null;
    }
}

function cell(text) {
    const td = document.createElement("td");
    td.textContent = text; // textContent, nie innerHTML - nazwa produktu nie moze wstrzyknac HTML/JS
    return td;
}

function button(label, onClick) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.addEventListener("click", onClick);
    return b;
}

async function loadProducts() {
    const res = await authFetch("/products");
    if (!res) return;
    const products = await res.json();

    const table = document.getElementById("productsTable");
    table.replaceChildren();

    products.forEach(p => {
        const row = document.createElement("tr");
        row.append(cell(p.id), cell(p.name), cell(p.target_price));

        const linkCell = document.createElement("td");
        const href = safeUrl(p.url);
        if (href) {
            const a = document.createElement("a");
            a.href = href;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            a.textContent = "link";
            linkCell.append(a);
        } else {
            linkCell.textContent = "niepoprawny adres";
        }
        row.append(linkCell);

        const actions = document.createElement("td");
        actions.append(
            button("Sprawdź cenę", () => checkPrice(p.id)),
            button("Historia", () => showHistory(p.id)),
            button("Edytuj", () => showEditModal(p.id, p.name, p.url, p.target_price)),
            button("Usuń", () => deleteProduct(p.id)),
        );
        row.append(actions);

        table.appendChild(row);
    });
}

async function addProduct() {
    const name = document.getElementById("name").value;
    const url = document.getElementById("url").value;
    const target_price = parseFloat(document.getElementById("target_price").value);

    const res = await authFetch("/products", {
        method: "POST",
        body: JSON.stringify({ name, url, target_price })
    });
    if (!res) return;

    if (res.ok) {
        alert("Dodano produkt!");
        loadProducts();
    } else {
        alert("Błąd przy dodawaniu produktu:\n" + await readError(res));
    }
}

async function checkPrice(id) {
    alert("Sprawdzanie ceny... to może potrwać kilka sekund.");

    const res = await authFetch(`/products/${id}/check-price`);
    if (!res) return;

    if (res.ok) {
        const data = await res.json();
        alert(`Aktualna cena: ${data.current_price} zł`);
    } else {
        alert("Nie udało się pobrać ceny.");
    }
}

async function showHistory(id) {
    const section = document.getElementById("history-section");
    const list = document.getElementById("history");

    section.classList.remove("hidden");
    list.textContent = "Ładowanie...";

    const res = await authFetch(`/products/${id}/history`);
    if (!res) return;
    const history = await res.json();

    list.replaceChildren();

    history.forEach(h => {
        const li = document.createElement("li");
        li.textContent = `Cena: ${h.price} zł | ${new Date(h.checked_at).toLocaleString("pl-PL")}`;
        list.appendChild(li);
    });
}

async function deleteProduct(id) {
    if (!confirm("Czy na pewno chcesz usunąć ten produkt i całą jego historię cen?")) {
        return;
    }

    const res = await authFetch(`/products/${id}`, { method: "DELETE" });
    if (!res) return;

    if (res.ok) {
        alert("Produkt usunięty pomyślnie!");
        loadProducts();
    } else {
        alert("Błąd przy usuwaniu produktu.");
    }
}


function showEditModal(id, name, url, target_price) {
    document.getElementById("edit-id").value = id;
    document.getElementById("edit-name").value = name;
    document.getElementById("edit-url").value = url;
    document.getElementById("edit-target_price").value = target_price;
    document.getElementById("edit-modal").classList.remove("hidden");
}

function closeEditModal() {
    document.getElementById("edit-modal").classList.add("hidden");
}

async function editProduct() {
    const id = document.getElementById("edit-id").value;
    const name = document.getElementById("edit-name").value;
    const url = document.getElementById("edit-url").value;
    const target_price = parseFloat(document.getElementById("edit-target_price").value);

    const res = await authFetch(`/products/${id}`, {
        method: "PUT",
        body: JSON.stringify({ name, url, target_price })
    });
    if (!res) return;

    if (res.ok) {
        alert("Produkt zaktualizowany!");
        closeEditModal();
        loadProducts();
    } else {
        alert("Błąd przy aktualizacji produktu:\n" + await readError(res));
    }
}
