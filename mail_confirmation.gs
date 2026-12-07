/**
 * Appli sport : e-mail de confirmation de création de compte.
 *
 * À coller dans un Google Sheet (Extensions › Apps Script), puis à déployer
 * comme « Application Web » (exécuter en tant que : moi ; accès : tout le monde).
 * La page envoie {pseudo, id, email} ; le script :
 *   - range l'inscription dans l'onglet « Comptes » du Sheet (privé, dans ton Drive) ;
 *   - envoie l'e-mail de bienvenue depuis ton Gmail.
 * Garde-fous contre les abus : 1 seul e-mail par adresse, 40 e-mails par jour au maximum,
 * contenu fixe (personne ne peut faire écrire autre chose à ton Gmail).
 */

const SITE = "https://baptisteganne85-sudo.github.io/appli-sport/";
const MAX_PAR_JOUR = 40;

function doPost(e) {
  try {
    const d = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    const email = String(d.email || "").trim().toLowerCase();
    const pseudo = String(d.pseudo || "").trim().slice(0, 24);
    const id = String(d.id || "").trim().slice(0, 20);
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email) || email.length > 120) return reponse(false, "adresse invalide");
    if (!/^[a-z0-9]{3,20}$/.test(id) || !pseudo) return reponse(false, "pseudo invalide");

    const verrou = LockService.getScriptLock();
    verrou.waitLock(10000);
    try {
      const feuille = onglet();
      const lignes = feuille.getDataRange().getValues();
      const aujourdHui = Utilities.formatDate(new Date(), "Europe/Paris", "yyyy-MM-dd");
      if (lignes.some(l => String(l[3]).toLowerCase() === email && String(l[2]) === id)) return reponse(true, "déjà envoyé");
      const duJour = lignes.filter(l => l[0] && Utilities.formatDate(new Date(l[0]), "Europe/Paris", "yyyy-MM-dd") === aujourdHui).length;
      if (duJour >= MAX_PAR_JOUR) return reponse(false, "limite du jour atteinte");
      feuille.appendRow([new Date(), pseudo, id, email]);
    } finally {
      verrou.releaseLock();
    }

    MailApp.sendEmail({
      to: email,
      subject: "Bienvenue sur Ma semaine sport, " + pseudo + " !",
      name: "Ma semaine sport",
      htmlBody:
        "<p>Bonjour " + echapper(pseudo) + ",</p>" +
        "<p>Ton compte <b>" + echapper(pseudo) + "</b> a bien été créé sur <b>Ma semaine sport</b>. " +
        "Il sera actif d'ici une heure environ.</p>" +
        "<p>Tu pourras alors te connecter sur tous tes appareils avec ton pseudo et ton code secret, " +
        "et retrouver tes sports, tes équipes et tes alertes.</p>" +
        "<p><a href=\"" + SITE + "\">Ouvrir Ma semaine sport</a></p>" +
        "<p style=\"color:#666;font-size:13px\">Garde bien ton code : il n'est jamais envoyé par e-mail. " +
        "Si tu n'es pas à l'origine de cette inscription, ignore simplement ce message.</p>"
    });
    return reponse(true, "envoyé");
  } catch (err) {
    return reponse(false, String(err));
  }
}

function onglet() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let f = ss.getSheetByName("Comptes");
  if (!f) {
    f = ss.insertSheet("Comptes");
    f.appendRow(["Date", "Pseudo", "Identifiant", "E-mail"]);
  }
  return f;
}

function echapper(t) {
  return String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;"}[c]));
}

function reponse(ok, info) {
  return ContentService.createTextOutput(JSON.stringify({ok: ok, info: info}))
    .setMimeType(ContentService.MimeType.JSON);
}

/** À lancer une fois à la main (bouton ▶ Exécuter) pour autoriser l'envoi de mails et créer l'onglet. */
function autoriser() {
  onglet();
  MailApp.getRemainingDailyQuota();
}
