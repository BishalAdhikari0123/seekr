"use strict";

const CONSENT_VERSION = "seekr-privacy-v1";
const TOKEN_KEY = "seekr.access_token";
const state = {
  token: sessionStorage.getItem(TOKEN_KEY),
  email: "",
  matches: [],
  jobs: [],
  applications: [],
  cvs: [],
  view: "matches",
};

const $ = (selector) => document.querySelector(selector);
const authScreen = $("#auth-screen");
const appScreen = $("#app-screen");
const authForm = $("#auth-form");
const authMessage = $("#auth-message");
const appMessage = $("#app-message");
let isRegistering = false;

function showMessage(target, text, success = false) {
  target.textContent = text || "";
  target.classList.toggle("success", Boolean(success && text));
}

function apiError(payload, fallback) {
  const detail = payload && payload.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => item.msg || "Invalid input").join(" ");
  }
  return fallback;
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) headers.set("Authorization", `Bearer ${state.token}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(path, { ...options, headers });
  if (response.status === 401 && state.token) {
    signOut();
    throw new Error("Your session expired. Please sign in again.");
  }
  if (!response.ok) {
    let payload = {};
    try {
      payload = await response.json();
    } catch {
      // The response may be empty for an error status.
    }
    throw new Error(apiError(payload, `Request failed (${response.status})`));
  }
  if (response.status === 204) return null;
  return response.json();
}

function setAuthMode(registering) {
  isRegistering = registering;
  $("#auth-eyebrow").textContent = registering ? "A FRESH START" : "WELCOME BACK";
  $("#auth-title").textContent = registering ? "Create your account" : "Sign in to Seekr";
  $("#auth-subtitle").textContent = registering
    ? "Set up your space for a more intentional job search."
    : "Pick up where your next opportunity begins.";
  $("#auth-password").autocomplete = registering ? "new-password" : "current-password";
  $("#auth-submit").textContent = registering ? "Create account →" : "Sign in →";
  $("#auth-switch-copy").textContent = registering ? "Already have an account?" : "New to Seekr?";
  $("#auth-switch").textContent = registering ? "Sign in" : "Create an account";
  $("#consent-row").classList.toggle("hidden", !registering);
  $("#account-consent").required = registering;
  $("#auth-password").minLength = registering ? 12 : 1;
  showMessage(authMessage, "");
}

function setView(view) {
  state.view = view;
  document.querySelectorAll(".view").forEach((section) => {
    section.classList.toggle("hidden", section.id !== `${view}-view`);
  });
  document.querySelectorAll(".nav-item[data-view]").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });
  const titles = {
    matches: ["YOUR OPPORTUNITIES", "A good fit, closer."],
    jobs: ["FIND YOUR NEXT ROLE", "Explore opportunities."],
    applications: ["YOUR PROGRESS", "Every step counts."],
    profile: ["YOUR PREFERENCES", "Make it yours."],
  };
  $("#view-eyebrow").textContent = titles[view][0];
  $("#view-title").textContent = titles[view][1];
  showMessage(appMessage, "");

  if (view === "matches") loadMatches();
  if (view === "jobs") loadJobs();
  if (view === "applications") loadApplications();
  if (view === "profile") {
    loadProfile();
    loadCVs();
  }
}

function showApp(email) {
  state.email = email;
  authScreen.classList.add("hidden");
  appScreen.classList.remove("hidden");
  $("#user-email").textContent = email;
  $("#user-avatar").textContent = (email.trim()[0] || "S").toUpperCase();
  setView("matches");
}

function signOut() {
  state.token = null;
  state.email = "";
  sessionStorage.removeItem(TOKEN_KEY);
  appScreen.classList.add("hidden");
  authScreen.classList.remove("hidden");
  showMessage(appMessage, "");
}

function listInput(value) {
  return value.split(",").map((part) => part.trim()).filter(Boolean);
}

function displayEmpty(container, title, description) {
  container.replaceChildren();
  const message = document.createElement("div");
  message.className = "empty-state";
  const heading = document.createElement("strong");
  heading.textContent = title;
  const detail = document.createElement("span");
  detail.textContent = description;
  message.append(heading, detail);
  container.append(message);
}

function addTagRow(parent, values, missing = false) {
  if (!values || values.length === 0) return;
  const row = document.createElement("div");
  row.className = "tag-row";
  values.slice(0, 8).forEach((value) => {
    const tag = document.createElement("span");
    tag.className = missing ? "tag missing" : "tag";
    tag.textContent = value;
    row.append(tag);
  });
  parent.append(row);
}

function formatJobSource(source) {
  const normalized = typeof source === "string" ? source.trim() : "";
  if (!normalized) return "Unknown";
  const knownSources = {
    adzuna: "Adzuna",
    greenhouse: "Greenhouse",
  };
  return (
    knownSources[normalized.toLowerCase()] ||
    normalized.replace(/[_-]+/g, " ").replace(/\b[a-z]/g, (letter) => letter.toUpperCase())
  );
}

function renderMatches(matches) {
  const container = $("#matches-list");
  container.replaceChildren();
  if (matches.length === 0) {
    displayEmpty(
      container,
      "Your next match starts with your profile.",
      "Add a few skills or target roles in Your profile, then check back for matches.",
    );
    return;
  }

  matches.forEach((match) => {
    const card = document.createElement("article");
    card.className = "match-card";
    const head = document.createElement("div");
    head.className = "match-head";
    const identity = document.createElement("div");
    const title = document.createElement("a");
    title.className = "match-title";
    title.href = match.canonical_url;
    title.target = "_blank";
    title.rel = "noopener noreferrer";
    title.textContent = match.title;
    const company = document.createElement("p");
    company.className = "match-company";
    company.textContent = match.company_name;
    const source = document.createElement("span");
    source.className = "source-badge";
    source.textContent = `Source: ${formatJobSource(match.source)}`;
    identity.append(title, company, source);
    const score = document.createElement("span");
    score.className = "score-pill";
    score.textContent = `${Math.round(match.score * 100)}% fit`;
    head.append(identity, score);

    const reasons = document.createElement("ul");
    reasons.className = "match-reasons";
    (match.why_matches || []).slice(0, 3).forEach((reason) => {
      const item = document.createElement("li");
      item.textContent = reason;
      reasons.append(item);
    });

    const actions = document.createElement("div");
    actions.className = "match-actions";
    const save = document.createElement("button");
    save.type = "button";
    save.className = "button button-primary";
    save.textContent = "Save role";
    save.addEventListener("click", () => saveMatch(match, save));
    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "button button-secondary";
    dismiss.textContent = "Not for me";
    dismiss.addEventListener("click", () => dismissMatch(match, card));
    const tailor = document.createElement("button");
    tailor.type = "button";
    tailor.className = "button button-secondary";
    tailor.textContent = "Tailor materials";
    tailor.addEventListener("click", () => tailorForMatch(match, tailor));
    const quickView = document.createElement("button");
    quickView.type = "button";
    quickView.className = "button button-secondary";
    quickView.textContent = "Quick view";
    quickView.addEventListener("click", () => showJobDetails(match.job_id));
    const open = document.createElement("a");
    open.className = "button button-secondary";
    open.href = match.canonical_url;
    open.target = "_blank";
    open.rel = "noopener noreferrer";
    open.textContent = "View listing ↗";
    actions.append(save, dismiss, tailor, quickView, open);

    card.append(head);
    addTagRow(card, match.matched_skills);
    addTagRow(card, match.missing_skills, true);
    if (reasons.childElementCount) card.append(reasons);
    const breakdown = document.createElement("details");
    breakdown.className = "match-breakdown";
    const breakdownTitle = document.createElement("summary");
    breakdownTitle.textContent = "How we calculated fit";
    breakdown.append(breakdownTitle);
    const breakdownRows = [
      ["Skills", "skill_overlap", "skills_known"],
      ["Role title", "title_fit", "title_known"],
      ["Location", "location_fit", "location_known"],
      ["Salary", "salary_fit", "salary_known"],
      ["Role description", "embedding_similarity", null],
      ["Listing freshness", "freshness", "freshness_known"],
    ];
    const featureValues = match.features || {};
    breakdownRows.forEach(([label, feature, known]) => {
      if (known && !featureValues[known]) return;
      const value = feature ? featureValues[feature] : null;
      const row = document.createElement("div");
      row.className = "breakdown-row";
      const name = document.createElement("span");
      name.textContent = label;
      const track = document.createElement("span");
      track.className = "breakdown-track";
      const bar = document.createElement("span");
      bar.className = "breakdown-bar";
      bar.style.width = `${Math.round(Math.max(0, Math.min(1, value ?? 0.5)) * 100)}%`;
      track.append(bar);
      const result = document.createElement("span");
      result.className = "breakdown-value";
      result.textContent = value === null
        ? "Profile data missing"
        : `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;
      row.append(name, track, result);
      breakdown.append(row);
    });
    card.append(breakdown);
    card.append(actions);
    container.append(card);
  });
}

function formatSalary(job) {
  if (job.minimum_salary == null && job.maximum_salary == null) return "";
  const low = job.minimum_salary == null
    ? job.maximum_salary
    : job.minimum_salary.toLocaleString();
  const high = job.maximum_salary == null
    ? job.minimum_salary
    : job.maximum_salary.toLocaleString();
  const range = low === high ? low : `${low}–${high}`;
  return `${job.salary_currency || ""} ${range}${job.salary_period ? ` / ${job.salary_period}` : ""}`.trim();
}

function renderJobs(jobs) {
  const container = $("#jobs-list");
  container.replaceChildren();
  if (!jobs.length) {
    displayEmpty(
      container,
      "No listings found",
      "Try a broader title or location, or adjust the filters.",
    );
    return;
  }
  jobs.forEach((job) => {
    const card = document.createElement("article");
    card.className = "match-card";
    const head = document.createElement("div");
    head.className = "match-head";
    const identity = document.createElement("div");
    const title = document.createElement("a");
    title.className = "match-title";
    title.href = job.canonical_url;
    title.target = "_blank";
    title.rel = "noopener noreferrer";
    title.textContent = job.title;
    const company = document.createElement("p");
    company.className = "match-company";
    company.textContent = job.company_name;
    identity.append(title, company);
    head.append(identity);
    card.append(head);
    const metadata = [job.location, job.work_mode, formatSalary(job)]
      .filter(Boolean)
      .join(" · ");
    if (metadata) {
      const detail = document.createElement("p");
      detail.className = "job-metadata";
      detail.textContent = metadata;
      card.append(detail);
    }
    const source = document.createElement("span");
    source.className = "source-badge";
    source.textContent = `Source: ${formatJobSource(job.source)}`;
    card.append(source);
    const actions = document.createElement("div");
    actions.className = "match-actions";
    const save = document.createElement("button");
    save.type = "button";
    save.className = "button button-primary";
    save.textContent = "Save role";
    save.addEventListener("click", () => saveMatch({ job_id: job.id }, save));
    const quickView = document.createElement("button");
    quickView.type = "button";
    quickView.className = "button button-secondary";
    quickView.textContent = "Quick view";
    quickView.addEventListener("click", () => showJobDetails(job.id));
    const tailor = document.createElement("button");
    tailor.type = "button";
    tailor.className = "button button-secondary";
    tailor.textContent = "Tailor CV";
    tailor.addEventListener("click", () => tailorForMatch({
      job_id: job.id,
      title: job.title,
    }, tailor));
    const open = document.createElement("a");
    open.className = "button button-secondary";
    open.href = job.canonical_url;
    open.target = "_blank";
    open.rel = "noopener noreferrer";
    open.textContent = "View listing ↗";
    actions.append(save, quickView, tailor, open);
    card.append(actions);
    container.append(card);
  });
}

async function showJobDetails(jobId) {
  const dialog = $("#job-detail-dialog");
  const description = $("#job-detail-description");
  const save = $("#job-detail-save");
  description.textContent = "Loading listing details…";
  $("#job-detail-title").textContent = "Job details";
  $("#job-detail-company").textContent = "";
  $("#job-detail-metadata").textContent = "";
  save.disabled = true;
  save.textContent = "Save role";
  save.onclick = null;
  $("#job-detail-original").href = "#";
  dialog.showModal();
  try {
    const job = await api(`/jobs/${encodeURIComponent(jobId)}`);
    $("#job-detail-title").textContent = job.title;
    $("#job-detail-company").textContent = job.company_name;
    $("#job-detail-metadata").textContent = [
      job.location,
      job.work_mode,
      formatSalary(job),
      job.posted_at ? `Posted ${new Date(job.posted_at).toLocaleDateString()}` : "",
      `Source: ${formatJobSource(job.source)}`,
    ].filter(Boolean).join(" · ");
    description.textContent = job.description || "No description was provided for this listing.";
    $("#job-detail-original").href = job.canonical_url;
    save.disabled = false;
    save.onclick = () => saveMatch({ job_id: job.id }, save);
  } catch (error) {
    description.textContent = `Could not load this listing: ${error.message}`;
  }
}

async function loadJobs(event) {
  if (event) event.preventDefault();
  if (!state.token) return;
  const container = $("#jobs-list");
  const params = new URLSearchParams();
  const query = $("#job-search-query").value.trim();
  const location = $("#job-search-location").value.trim();
  const workMode = $("#job-search-mode").value;
  const postedWithin = $("#job-search-posted").value;
  const minimumSalary = $("#job-search-min-salary").value;
  const salaryCurrency = $("#job-search-currency").value;
  const sort = $("#job-search-sort").value;
  if ((minimumSalary || sort !== "newest") && !salaryCurrency) {
    showMessage(appMessage, "Select a salary currency to filter or sort by salary.");
    return;
  }
  container.setAttribute("aria-busy", "true");
  if (query) params.set("q", query);
  if (location) params.set("location", location);
  if (workMode) params.set("work_mode", workMode);
  if (postedWithin) params.set("posted_within_days", postedWithin);
  if (minimumSalary) params.set("minimum_salary", minimumSalary);
  if (salaryCurrency) params.set("salary_currency", salaryCurrency);
  if (sort) params.set("sort", sort);
  try {
    state.jobs = await api(`/jobs?${params.toString()}`);
    renderJobs(state.jobs);
    showMessage(appMessage, "");
  } catch (error) {
    showMessage(appMessage, error.message);
  } finally {
    container.removeAttribute("aria-busy");
  }
}

async function loadMatches() {
  if (!state.token) return;
  const container = $("#matches-list");
  container.setAttribute("aria-busy", "true");
  try {
    const matches = await api("/matches?limit=20");
    state.matches = matches;
    renderMatches(matches);
    showMessage(appMessage, "");
  } catch (error) {
    if (error.message.includes("Add skills or target job titles")) {
      displayEmpty(
        container,
        "Let’s set your direction first.",
        "Add skills or target job titles in Your profile to generate job matches.",
      );
    } else {
      showMessage(appMessage, error.message);
    }
  } finally {
    container.removeAttribute("aria-busy");
  }
}

async function saveMatch(match, button) {
  button.disabled = true;
  try {
    await api("/applications", {
      method: "POST",
      body: JSON.stringify({ job_id: match.job_id, status: "saved" }),
    });
    await api("/feedback", {
      method: "POST",
      body: JSON.stringify({ job_id: match.job_id, action: "saved" }),
    });
    button.textContent = "Saved ✓";
    showMessage(appMessage, "Role saved to your applications.", true);
  } catch (error) {
    showMessage(appMessage, error.message);
    button.disabled = false;
  }
}

async function dismissMatch(match, card) {
  try {
    await api("/feedback", {
      method: "POST",
      body: JSON.stringify({ job_id: match.job_id, action: "dismissed" }),
    });
    card.remove();
    state.matches = state.matches.filter((item) => item.job_id !== match.job_id);
    if (state.matches.length === 0) {
      displayEmpty($("#matches-list"), "That’s all for now.", "Check back after new roles are added.");
    }
    showMessage(appMessage, "Thanks. We’ll use that feedback to improve your matches.", true);
  } catch (error) {
    showMessage(appMessage, error.message);
  }
}

function renderTailoring(result, parsedCV, match) {
  const container = $("#tailoring-results");
  container.replaceChildren();
  const sections = [
    ["CV bullet suggestions", result.cv_bullet_suggestions || []],
    ["Cover letter paragraphs", result.cover_letter_paragraphs || []],
  ];
  sections.forEach(([heading, statements]) => {
    const title = document.createElement("h3");
    title.textContent = heading;
    container.append(title);
    const list = document.createElement("ol");
    statements.forEach((statement) => {
      const item = document.createElement("li");
      item.textContent = statement.text;
      (statement.evidence || []).forEach((evidence) => {
        const quote = document.createElement("blockquote");
        quote.textContent = `CV evidence: “${evidence.quote}”`;
        item.append(quote);
      });
      list.append(item);
    });
    container.append(list);
  });
  const actions = document.createElement("div");
  actions.className = "match-actions";
  const editCV = document.createElement("button");
  editCV.type = "button";
  editCV.className = "button button-primary";
  editCV.textContent = "Edit a UK-style CV";
  editCV.addEventListener("click", () => {
    $("#tailoring-dialog").close();
    openUKCVDraft(parsedCV, result, match);
  });
  actions.append(editCV);
  container.append(actions);
  $("#tailoring-dialog").showModal();
}

function createDraftField(labelText, name, value, multiline = false) {
  const label = document.createElement("label");
  label.textContent = labelText;
  const input = document.createElement(multiline ? "textarea" : "input");
  input.name = name;
  input.value = value || "";
  if (multiline) input.rows = 4;
  label.append(input);
  return { label, input };
}

function appendUKCVExperience(container, role, index) {
  const fieldset = document.createElement("fieldset");
  fieldset.className = "uk-cv-entry";
  const legend = document.createElement("legend");
  legend.textContent = `Role ${index + 1}`;
  fieldset.append(legend);
  const fields = [
    createDraftField("Job title", `experience-${index}-title`, role.title),
    createDraftField("Employer", `experience-${index}-employer`, role.employer),
    createDraftField("Start date", `experience-${index}-start`, role.start_date),
    createDraftField("End date", `experience-${index}-end`, role.end_date),
    createDraftField(
      "Achievements (one per line)",
      `experience-${index}-accomplishments`,
      (role.accomplishments || []).join("\n"),
      true,
    ),
  ];
  fields[4].label.classList.add("uk-cv-wide");
  fields.forEach(({ label }) => fieldset.append(label));
  container.append(fieldset);
}

function appendUKCVEducation(container, study, index) {
  const fieldset = document.createElement("fieldset");
  fieldset.className = "uk-cv-entry";
  const legend = document.createElement("legend");
  legend.textContent = `Qualification ${index + 1}`;
  fieldset.append(legend);
  [
    createDraftField("Qualification", `education-${index}-qualification`, study.qualification),
    createDraftField("Institution", `education-${index}-institution`, study.institution),
    createDraftField("Start date", `education-${index}-start`, study.start_date),
    createDraftField("End date", `education-${index}-end`, study.end_date),
  ].forEach(({ label }) => fieldset.append(label));
  container.append(fieldset);
}

function openUKCVDraft(parsedCV, tailoring, match) {
  const form = $("#uk-cv-draft-form");
  form.reset();
  form.elements.namedItem("target_job_title").value = match.title;
  form.elements.namedItem("skills").value = (parsedCV.skills || []).join(", ");
  const experienceContainer = $("#uk-cv-experience");
  const educationContainer = $("#uk-cv-education");
  experienceContainer.replaceChildren();
  educationContainer.replaceChildren();

  (parsedCV.experience || []).forEach((role, index) => {
    appendUKCVExperience(experienceContainer, role, index);
  });

  (parsedCV.education || []).forEach((study, index) => {
    appendUKCVEducation(educationContainer, study, index);
  });

  const suggestions = $("#uk-cv-suggestions");
  suggestions.replaceChildren();
  const bulletSuggestions = tailoring.cv_bullet_suggestions || [];
  if (!bulletSuggestions.length) {
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent = "No tailored bullet suggestions were returned.";
    suggestions.append(note);
  }
  bulletSuggestions.forEach((suggestion) => {
    const item = document.createElement("div");
    item.className = "uk-cv-suggestion";
    const text = document.createElement("p");
    text.textContent = suggestion.text;
    const roleLabel = document.createElement("label");
    roleLabel.textContent = "Add to experience";
    const roleSelect = document.createElement("select");
    roleSelect.setAttribute("aria-label", "Choose which role receives this CV suggestion");
    (parsedCV.experience || []).forEach((role, index) => {
      const option = document.createElement("option");
      option.value = String(index);
      option.textContent = [role.title, role.employer].filter(Boolean).join(" · ");
      roleSelect.append(option);
    });
    const evidence = (suggestion.evidence || []).find((item) =>
      item.source_fact_id.startsWith("experience:"),
    );
    const evidenceIndex = evidence
      ? Number(evidence.source_fact_id.split(":")[1])
      : -1;
    if (evidenceIndex >= 0 && evidenceIndex < roleSelect.options.length) {
      roleSelect.value = String(evidenceIndex);
    }
    roleLabel.append(roleSelect);
    const addButton = document.createElement("button");
    addButton.type = "button";
    addButton.className = "button button-secondary";
    addButton.textContent = "Add suggestion";
    addButton.disabled = roleSelect.options.length === 0;
    addButton.addEventListener("click", () => {
      const index = roleSelect.value;
      const accomplishments = form.elements.namedItem(
        `experience-${index}-accomplishments`,
      );
      if (!accomplishments) return;
      const existing = accomplishments.value
        .split(/\r?\n/)
        .map((value) => value.trim())
        .filter(Boolean);
      if (!existing.includes(suggestion.text)) {
        accomplishments.value = [...existing, suggestion.text].join("\n");
      }
    });
    item.append(text, roleLabel, addButton);
    suggestions.append(item);
  });
  $("#uk-cv-export-status").textContent = "";
  $("#uk-cv-dialog").showModal();
}

async function exportUKCVDraft(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = $("#uk-cv-export");
  const value = (name) => form.elements.namedItem(name).value.trim();
  const lines = (name) => value(name).split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const experience = Array.from($("#uk-cv-experience").querySelectorAll("fieldset"))
    .map((_fieldset, index) => ({
      title: value(`experience-${index}-title`),
      employer: value(`experience-${index}-employer`) || null,
      start_date: value(`experience-${index}-start`) || null,
      end_date: value(`experience-${index}-end`) || null,
      accomplishments: lines(`experience-${index}-accomplishments`),
    }))
    .filter((role) => role.title);
  const education = Array.from($("#uk-cv-education").querySelectorAll("fieldset"))
    .map((_fieldset, index) => ({
      qualification: value(`education-${index}-qualification`),
      institution: value(`education-${index}-institution`) || null,
      start_date: value(`education-${index}-start`) || null,
      end_date: value(`education-${index}-end`) || null,
    }))
    .filter((study) => study.qualification);
  const draft = {
    full_name: value("full_name"),
    email: value("email") || null,
    phone: value("phone") || null,
    location: value("location") || null,
    target_job_title: value("target_job_title"),
    professional_profile: value("professional_profile"),
    skills: value("skills").split(",").map((skill) => skill.trim()).filter(Boolean),
    experience,
    education,
  };
  submit.disabled = true;
  $("#uk-cv-export-status").textContent = "Preparing your CV…";
  try {
    const response = await fetch("/cv/draft/export", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${state.token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(draft),
    });
    if (response.status === 401 && state.token) {
      signOut();
      throw new Error("Your session expired. Please sign in again.");
    }
    if (!response.ok) {
      let payload = {};
      try {
        payload = await response.json();
      } catch {
        // The response may be empty for an error status.
      }
      throw new Error(apiError(payload, `CV export failed (${response.status})`));
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = "Seekr-UK-CV.docx";
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    $("#uk-cv-export-status").textContent = "Your editable UK-style CV was downloaded.";
  } catch (error) {
    $("#uk-cv-export-status").textContent = error.message;
  } finally {
    submit.disabled = false;
  }
}

async function tailorForMatch(match, button) {
  const defaultLabel = button.textContent;
  let cvs;
  try {
    cvs = await api("/cv");
  } catch (error) {
    showMessage(appMessage, error.message);
    return;
  }
  const parsedCV = cvs.find((cv) => cv.parsed);
  if (!parsedCV) {
    showMessage(appMessage, "Upload and parse a CV in Your profile before tailoring.");
    setView("profile");
    return;
  }
  const consent = window.confirm(
    "With your consent, Seekr will send structured facts from your parsed CV and this job description to the configured AI provider. The uploaded CV file is not sent again. Continue?",
  );
  if (!consent) return;
  button.disabled = true;
  button.textContent = "Working…";
  try {
    const result = await api("/tailoring", {
      method: "POST",
      body: JSON.stringify({
        cv_document_id: parsedCV.id,
        job_id: match.job_id,
        ai_processing_consent: true,
        consent_version: CONSENT_VERSION,
      }),
    });
    renderTailoring(result, parsedCV.parsed, match);
  } catch (error) {
    showMessage(appMessage, error.message);
  } finally {
    button.disabled = false;
    button.textContent = defaultLabel;
  }
}

function renderApplications(applications) {
  const container = $("#applications-list");
  container.replaceChildren();
  if (applications.length === 0) {
    displayEmpty(
      container,
      "Your story is just getting started.",
      "Save a role from For you to keep track of your next step.",
    );
    return;
  }
  applications.forEach((application) => {
    const card = document.createElement("article");
    card.className = "application-card";
    const info = document.createElement("div");
    const title = document.createElement("h3");
    title.textContent = application.title;
    const company = document.createElement("p");
    company.textContent = application.company_name;
    const date = document.createElement("span");
    date.className = "application-meta";
    date.textContent = `Updated ${new Date(application.updated_at).toLocaleDateString()}`;
    info.append(title, company, date);
    const status = document.createElement("select");
    status.setAttribute("aria-label", `Application status for ${application.title}`);
    ["saved", "applied", "interview", "offer", "rejected"].forEach((value) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = value[0].toUpperCase() + value.slice(1);
      option.selected = value === application.status;
      status.append(option);
    });
    status.addEventListener("change", async () => {
      try {
        const updated = await api(`/applications/${application.id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: status.value }),
        });
        Object.assign(application, updated);
        renderApplications(state.applications);
        showMessage(appMessage, "Application status updated.", true);
      } catch (error) {
        showMessage(appMessage, error.message);
        status.value = application.status;
      }
    });
    const editor = document.createElement("div");
    editor.className = "application-editor";
    const notesLabel = document.createElement("label");
    notesLabel.textContent = "Private notes";
    const notes = document.createElement("textarea");
    notes.maxLength = 10000;
    notes.value = application.notes || "";
    notesLabel.append(notes);
    const followUpLabel = document.createElement("label");
    followUpLabel.textContent = "Follow up on";
    const followUp = document.createElement("input");
    followUp.type = "date";
    followUp.value = application.follow_up_at
      ? new Date(application.follow_up_at).toISOString().slice(0, 10)
      : "";
    followUpLabel.append(followUp);
    if (followUp.value) {
      const today = new Date();
      const todayKey = [
        today.getFullYear(),
        String(today.getMonth() + 1).padStart(2, "0"),
        String(today.getDate()).padStart(2, "0"),
      ].join("-");
      const reminder = document.createElement("small");
      reminder.className = "follow-up-status";
      reminder.textContent = followUp.value < todayKey
        ? "Follow-up is overdue"
        : followUp.value === todayKey
          ? "Follow-up is due today"
          : `Reminder set for ${new Date(application.follow_up_at).toLocaleDateString()}`;
      followUpLabel.append(reminder);
    }
    const saveDetails = document.createElement("button");
    saveDetails.type = "button";
    saveDetails.className = "button button-secondary";
    saveDetails.textContent = "Save notes & reminder";
    saveDetails.addEventListener("click", async () => {
      saveDetails.disabled = true;
      try {
        const updated = await api(`/applications/${application.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            notes: notes.value,
            follow_up_at: followUp.value
              ? new Date(`${followUp.value}T12:00:00Z`).toISOString()
              : null,
          }),
        });
        Object.assign(application, updated);
        renderApplications(state.applications);
        showMessage(appMessage, "Notes and follow-up reminder saved.", true);
      } catch (error) {
        showMessage(appMessage, error.message);
        saveDetails.disabled = false;
      }
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button button-secondary";
    remove.textContent = "Remove from tracker";
    remove.setAttribute("aria-label", `Remove ${application.title} from tracker`);
    remove.addEventListener("click", async () => {
      if (!window.confirm(
        `Remove "${application.title}" from your tracker? Its notes and status history will also be deleted.`,
      )) return;
      remove.disabled = true;
      try {
        await api(`/applications/${application.id}`, { method: "DELETE" });
        state.applications = state.applications.filter(
          (item) => item.id !== application.id,
        );
        renderApplications(state.applications);
        showMessage(appMessage, "Application removed from your tracker.", true);
      } catch (error) {
        showMessage(appMessage, error.message);
        remove.disabled = false;
      }
    });
    editor.append(notesLabel, followUpLabel, saveDetails, remove);
    const history = document.createElement("ol");
    history.className = "status-history";
    (application.status_history || []).forEach((event) => {
      const entry = document.createElement("li");
      const transition = event.from_status
        ? `${event.from_status} → ${event.to_status}`
        : `Added as ${event.to_status}`;
      entry.textContent = `${transition} · ${new Date(event.created_at).toLocaleDateString()}`;
      history.append(entry);
    });
    card.append(info, status, editor);
    if (history.childElementCount) card.append(history);
    container.append(card);
  });
}

async function loadApplications() {
  try {
    state.applications = await api("/applications?limit=100");
    renderApplications(state.applications);
  } catch (error) {
    showMessage(appMessage, error.message);
  }
}

function selectedValues(select) {
  return Array.from(select.selectedOptions, (option) => option.value);
}

function fillProfile(profile) {
  $("#profile-skills").value = (profile.skills || []).join(", ");
  $("#profile-titles").value = (profile.target_titles || []).join(", ");
  $("#profile-locations").value = (profile.preferred_locations || []).join(", ");
  $("#profile-seniority").value = profile.seniority || "";
  const modes = new Set(profile.work_modes || []);
  Array.from($("#profile-work-modes").options).forEach((option) => {
    option.selected = modes.has(option.value);
  });
  $("#profile-min-salary").value = profile.minimum_salary ?? "";
  $("#profile-max-salary").value = profile.maximum_salary ?? "";
  $("#profile-currency").value = profile.salary_currency || "";
  $("#profile-period").value = profile.salary_period || "";
  $("#profile-blacklist").value = (profile.blacklisted_companies || []).join(", ");
}

async function loadProfile() {
  try {
    fillProfile(await api("/profile"));
  } catch (error) {
    showMessage(appMessage, error.message);
  }
}

async function saveProfile(event) {
  event.preventDefault();
  const minimum = $("#profile-min-salary").value;
  const maximum = $("#profile-max-salary").value;
  const currency = $("#profile-currency").value;
  const period = $("#profile-period").value;
  const payload = {
    skills: listInput($("#profile-skills").value),
    target_titles: listInput($("#profile-titles").value),
    preferred_locations: listInput($("#profile-locations").value),
    seniority: $("#profile-seniority").value || null,
    work_modes: selectedValues($("#profile-work-modes")),
    minimum_salary: minimum ? Number(minimum) : null,
    maximum_salary: maximum ? Number(maximum) : null,
    salary_currency: currency || null,
    salary_period: period || null,
    blacklisted_companies: listInput($("#profile-blacklist").value),
  };
  const status = $("#profile-save-status");
  status.textContent = "Saving…";
  try {
    fillProfile(await api("/profile", {
      method: "PUT",
      body: JSON.stringify(payload),
    }));
    status.textContent = "Preferences saved.";
    showMessage(appMessage, "Your preferences are up to date.", true);
  } catch (error) {
    status.textContent = "";
    showMessage(appMessage, error.message);
  }
}

function renderCVs(cvs) {
  const container = $("#cv-list");
  const extractedContainer = $("#cv-extracted-list");
  container.replaceChildren();
  extractedContainer.replaceChildren();
  if (!cvs.length) {
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent = "No CV uploaded yet.";
    container.append(note);
    return;
  }
  cvs.forEach((cv, index) => {
    const item = document.createElement("div");
    item.className = "cv-item";
    const details = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = `CV ${index + 1} · ${cv.media_type === "application/pdf" ? "PDF" : "DOCX"}`;
    const subtitle = document.createElement("p");
    subtitle.className = "muted";
    subtitle.textContent = cv.parsed
      ? `${cv.parsed.skills.length} parsed skills · uploaded ${new Date(cv.uploaded_at).toLocaleDateString()}`
      : `Uploaded ${new Date(cv.uploaded_at).toLocaleDateString()} · not parsed`;
    const parseStatus = document.createElement("p");
    parseStatus.className = "cv-parse-status";
    parseStatus.setAttribute("role", "status");
    parseStatus.setAttribute("aria-live", "polite");
    details.append(title, subtitle, parseStatus);
    const actions = document.createElement("div");
    actions.className = "cv-actions";
    const read = document.createElement("button");
    read.type = "button";
    read.className = "button button-secondary";
    read.textContent = "Read CV";
    read.addEventListener("click", () => readCV(cv.id, read, parseStatus));
    actions.append(read);
    if (!cv.parsed) {
      const parse = document.createElement("button");
      parse.type = "button";
      parse.className = "button button-secondary";
      parse.textContent = "Parse with AI";
      parse.addEventListener("click", () => parseCV(cv.id, parse, parseStatus));
      actions.append(parse);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button button-secondary";
    remove.textContent = "Delete";
    remove.addEventListener("click", () => deleteCV(cv.id));
    actions.append(remove);
    item.append(details, actions);
    container.append(item);
    if (cv.parsed) renderParsedCV(cv, index, extractedContainer);
  });
}

function renderParsedCV(cv, index, container) {
  const review = document.createElement("article");
  review.className = "cv-review";
  const heading = document.createElement("h3");
  heading.textContent = `Extracted details from CV ${index + 1}`;
  review.append(heading);
  const skills = cv.parsed.skills || [];
  const skillSummary = document.createElement("p");
  skillSummary.textContent = skills.length
    ? `Skills: ${skills.join(", ")}`
    : "No skills were extracted.";
  review.append(skillSummary);
  const experience = cv.parsed.experience || [];
  if (experience.length) {
    const experienceTitle = document.createElement("strong");
    experienceTitle.textContent = "Experience";
    const experienceList = document.createElement("ul");
    experience.slice(0, 5).forEach((role) => {
      const entry = document.createElement("li");
      const employer = role.employer ? ` · ${role.employer}` : "";
      entry.textContent = `${role.title}${employer}`;
      experienceList.append(entry);
    });
    review.append(experienceTitle, experienceList);
  }
  const education = cv.parsed.education || [];
  if (education.length) {
    const educationTitle = document.createElement("strong");
    educationTitle.textContent = "Education";
    const educationList = document.createElement("ul");
    education.slice(0, 5).forEach((study) => {
      const entry = document.createElement("li");
      entry.textContent = study.institution
        ? `${study.qualification} · ${study.institution}`
        : study.qualification;
      educationList.append(entry);
    });
    review.append(educationTitle, educationList);
  }
  const actions = document.createElement("div");
  actions.className = "match-actions";
  if (experience.length) {
    const roleSelect = document.createElement("select");
    roleSelect.setAttribute("aria-label", "Choose an extracted role for your target titles");
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "Choose a role to target";
    roleSelect.append(placeholder);
    experience.forEach((role) => {
      const option = document.createElement("option");
      option.value = role.title;
      option.textContent = role.title;
      roleSelect.append(option);
    });
    const useRole = document.createElement("button");
    useRole.type = "button";
    useRole.className = "button button-secondary";
    useRole.textContent = "Use selected role";
    useRole.addEventListener("click", () => {
      if (!roleSelect.value) return;
      const currentTitles = listInput($("#profile-titles").value);
      if (!currentTitles.some((title) => title.toLocaleLowerCase() === roleSelect.value.toLocaleLowerCase())) {
        currentTitles.push(roleSelect.value);
      }
      $("#profile-titles").value = currentTitles.join(", ");
      showMessage(
        appMessage,
        "The selected role is in your profile form. Review it and save your preferences.",
        true,
      );
    });
    actions.append(roleSelect, useRole);
  }
  const applySkills = document.createElement("button");
  applySkills.type = "button";
  applySkills.className = "button button-secondary";
  applySkills.textContent = "Add extracted skills to profile";
  applySkills.addEventListener("click", () => {
    const currentSkills = listInput($("#profile-skills").value);
    const combined = new Map(
      [...currentSkills, ...skills].map((skill) => [skill.toLocaleLowerCase(), skill]),
    );
    $("#profile-skills").value = [...combined.values()].join(", ");
    if (!$("#profile-seniority").value && cv.parsed.seniority) {
      $("#profile-seniority").value = cv.parsed.seniority;
    }
    showMessage(
      appMessage,
      "Extracted skills are in your profile form. Review them and save your preferences.",
      true,
    );
  });
  actions.append(applySkills);
  review.append(actions);
  container.append(review);
}

async function loadCVs() {
  try {
    state.cvs = await api("/cv");
    renderCVs(state.cvs);
  } catch (error) {
    showMessage(appMessage, error.message);
  }
}

async function readCV(id, button, status) {
  status.textContent = "";
  button.disabled = true;
  button.textContent = "Reading…";
  try {
    const result = await api(`/cv/${id}/text`);
    $("#cv-text-content").textContent = result.text;
    $("#cv-text-dialog").showModal();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = "Read CV";
  }
}

async function uploadCV(event) {
  event.preventDefault();
  const file = $("#cv-file").files[0];
  if (!file) return;
  const data = new FormData();
  data.append("file", file);
  try {
    await api("/cv", { method: "POST", body: data });
    $("#cv-form").reset();
    await loadCVs();
    showMessage(appMessage, "CV uploaded and encrypted successfully.", true);
  } catch (error) {
    showMessage(appMessage, error.message);
  }
}

async function parseCV(id, button, status) {
  const allowed = window.confirm(
    "With your consent, Seekr will send the selected CV text to the configured AI provider to extract structured facts. Continue?",
  );
  if (!allowed) return;
  status.textContent = "";
  button.disabled = true;
  button.textContent = "Parsing…";
  try {
    await api(`/cv/${id}/parse`, {
      method: "POST",
      body: JSON.stringify({
        ai_processing_consent: true,
        consent_version: CONSENT_VERSION,
      }),
    });
    await loadCVs();
    showMessage(appMessage, "CV parsed. Review the extracted information in your profile.", true);
  } catch (error) {
    button.disabled = false;
    button.textContent = "Parse with AI";
    showMessage(appMessage, error.message);
    status.textContent = error.message;
  }
}

async function deleteCV(id) {
  if (!window.confirm("Delete this CV and its parsed data? This cannot be undone.")) return;
  try {
    await api(`/cv/${id}`, { method: "DELETE" });
    await loadCVs();
    showMessage(appMessage, "CV deleted.", true);
  } catch (error) {
    showMessage(appMessage, error.message);
  }
}

authForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = $("#auth-submit");
  const email = $("#auth-email").value.trim().toLowerCase();
  const password = $("#auth-password").value;
  if (isRegistering && !$("#account-consent").checked) {
    showMessage(authMessage, "Please agree to the privacy notice to create your account.");
    return;
  }
  submit.disabled = true;
  showMessage(authMessage, "");
  try {
    const response = await api(
      isRegistering ? "/auth/register" : "/auth/login",
      {
        method: "POST",
        body: JSON.stringify(
          isRegistering
            ? {
                email,
                password,
                consent: true,
                consent_version: CONSENT_VERSION,
              }
            : { email, password },
        ),
      },
    );
    state.token = response.access_token;
    sessionStorage.setItem(TOKEN_KEY, state.token);
    showApp(email);
  } catch (error) {
    showMessage(
      authMessage,
      error.message === "Incorrect email or password"
        ? "That email and password combination doesn’t match. Check your details and try again."
        : error.message,
    );
  } finally {
    submit.disabled = false;
  }
});

$("#auth-switch").addEventListener("click", () => setAuthMode(!isRegistering));
$("#auth-email").addEventListener("blur", (event) => {
  event.currentTarget.value = event.currentTarget.value.trim().toLowerCase();
});
$("#sign-out").addEventListener("click", signOut);
document.querySelectorAll(".nav-item[data-view]").forEach((button) => {
  button.addEventListener("click", () => setView(button.dataset.view));
});
$("#refresh-matches").addEventListener("click", loadMatches);
$("#refresh-jobs").addEventListener("click", loadJobs);
$("#job-search-form").addEventListener("submit", loadJobs);
$("#refresh-applications").addEventListener("click", loadApplications);
$("#profile-form").addEventListener("submit", saveProfile);
$("#cv-form").addEventListener("submit", uploadCV);
$("#uk-cv-draft-form").addEventListener("submit", exportUKCVDraft);
$("#uk-cv-add-experience").addEventListener("click", () => {
  appendUKCVExperience($("#uk-cv-experience"), { accomplishments: [] }, $("#uk-cv-experience").children.length);
});
$("#uk-cv-add-education").addEventListener("click", () => {
  appendUKCVEducation($("#uk-cv-education"), {}, $("#uk-cv-education").children.length);
});
$("#tailoring-close").addEventListener("click", () => $("#tailoring-dialog").close());
$("#job-detail-close").addEventListener("click", () => $("#job-detail-dialog").close());
$("#cv-text-close").addEventListener("click", () => $("#cv-text-dialog").close());
$("#uk-cv-close").addEventListener("click", () => $("#uk-cv-dialog").close());
async function restoreSession() {
  if (!state.token) return;
  try {
    const user = await api("/auth/me");
    showApp(user.email);
  } catch (error) {
    sessionStorage.removeItem(TOKEN_KEY);
    state.token = null;
    if (error.message === "Your session expired. Please sign in again.") {
      showMessage(authMessage, error.message);
    }
  }
}

setAuthMode(false);
restoreSession();
