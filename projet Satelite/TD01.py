import shutil
from sqlitedict import SqliteDict

# =====================================================================
# CONFIGURATION
# =====================================================================
DB_PATH = "Base_de_données_Flavio_Projet_phase2.db"   # <- adapte le chemin
DB_TEST = "nanoOrbit_test.db"      # copie jetable pour les tests
# Les triggers de la phase 2 (RG-S06, RG-I03, RG-F02/F03, RG-M04) existent deja
# dans ta base sous d'autres noms. True = on les supprime pour que les triggers
# T01-T06 de la phase 4 soient les seuls actifs (messages d'erreur propres).
SUPPRIMER_ANCIENS_TRIGGERS = True

conn = None
_db = None


# =====================================================================
# PARTIE 1 - OUTILS DE CONNEXION (sqlitedict)
# =====================================================================
def ouvrir_base(chemin):
    """Ouvre la base avec sqlitedict et expose la connexion SQL (db.conn)."""
    global _db, conn
    _db = SqliteDict(chemin, tablename="kv_tmp", flag="c", autocommit=False)
    conn = _db.conn
    conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()


def fermer_base():
    _db.close()


def lire(sql, args=()):
    """SELECT -> liste de tuples."""
    return list(conn.select(sql, args))


def ecrire(sql, args=()):
    """INSERT / UPDATE / DDL : execute puis commit (le commit leve l'erreur
    eventuelle, par ex. celle d'un trigger RAISE(ABORT))."""
    conn.execute(sql, args)
    conn.commit()


def partie_1():
    print("\n===== PARTIE 1 : verification de la connexion =====")
    for s in lire("SELECT * FROM SATELLITE"):
        print(s)
    print("Triggers presents :", [r[0] for r in lire(
        "SELECT name FROM sqlite_master WHERE type='trigger' ORDER BY name")])


# =====================================================================
# PARTIE 2 - TRIGGERS T01 a T07
# NB : en SQLite, RAISE(ABORT, ...) n'accepte qu'un TEXTE FIXE (pas de
# concatenation) : on ne peut donc pas y mettre l'id du satellite. L'id
# est affiche cote Python dans tester() (colonne "valeurs").
# =====================================================================
ANCIENS_TRIGGERS = ["trg_part_s06_i", "trg_fenetre_s06_i", "trg_emb_i03_i",
                    "trg_fenetre_overlap_i", "trg_part_m04_i"]

TRIGGERS = {
"T01": """
CREATE TRIGGER trg_T01_satellite_desorbite
BEFORE INSERT ON PARTICIPATION
FOR EACH ROW
WHEN (SELECT statut FROM SATELLITE WHERE id_satellite = NEW.id_satellite) = 'Desorbite'
BEGIN
    SELECT RAISE(ABORT, 'RG-S06 : satellite Desorbite, participation a une mission interdite');
END""",
"T02": """
CREATE TRIGGER trg_T02_fenetre_satellite_desorbite
BEFORE INSERT ON FENETRE_COM
FOR EACH ROW
WHEN (SELECT statut FROM SATELLITE WHERE id_satellite = NEW.id_satellite) = 'Desorbite'
BEGIN
    SELECT RAISE(ABORT, 'RG-S06 : satellite Desorbite, nouvelle fenetre de communication interdite');
END""",
"T03": """
CREATE TRIGGER trg_T03_instrument_deja_embarque
BEFORE INSERT ON EMBARQUEMENT
FOR EACH ROW
WHEN (SELECT COUNT(*) FROM EMBARQUEMENT e
      WHERE e.ref_instrument = NEW.ref_instrument
        AND e.id_satellite <> NEW.id_satellite
        AND (e.date_retrait IS NULL OR e.date_retrait > NEW.date_integration)
        AND (NEW.date_retrait IS NULL OR NEW.date_retrait > e.date_integration)) > 0
BEGIN
    SELECT RAISE(ABORT, 'RG-I03 : instrument deja embarque sur un autre satellite a cette periode');
END""",
"T04": """
CREATE TRIGGER trg_T04_chevauchement_satellite
BEFORE INSERT ON FENETRE_COM
FOR EACH ROW
WHEN EXISTS (SELECT 1 FROM FENETRE_COM f
             WHERE f.id_satellite = NEW.id_satellite
               AND datetime(f.datetime_debut) < datetime(NEW.datetime_debut, '+' || NEW.duree || ' seconds')
               AND datetime(NEW.datetime_debut) < datetime(f.datetime_debut, '+' || f.duree || ' seconds'))
BEGIN
    SELECT RAISE(ABORT, 'RG-F02 : chevauchement temporel detecte pour ce satellite');
END""",
"T05": """
CREATE TRIGGER trg_T05_chevauchement_station
BEFORE INSERT ON FENETRE_COM
FOR EACH ROW
WHEN EXISTS (SELECT 1 FROM FENETRE_COM f
             WHERE f.code_station = NEW.code_station
               AND datetime(f.datetime_debut) < datetime(NEW.datetime_debut, '+' || NEW.duree || ' seconds')
               AND datetime(NEW.datetime_debut) < datetime(f.datetime_debut, '+' || f.duree || ' seconds'))
BEGIN
    SELECT RAISE(ABORT, 'RG-F03 : chevauchement temporel detecte pour cette station');
END""",
"T06": """
CREATE TRIGGER trg_T06_mission_terminee
BEFORE INSERT ON PARTICIPATION
FOR EACH ROW
WHEN (SELECT statut_mission FROM MISSION WHERE id_mission = NEW.id_mission) = 'Terminee'
BEGIN
    SELECT RAISE(ABORT, 'RG-M04 : mission Terminee, nouvelle assignation de satellite interdite');
END""",
# ---- Bonus T07 (RG-I04) : trace dans LOG_ALERTES ----
"T07": """
CREATE TRIGGER trg_T07_instrument_hs_30j
BEFORE UPDATE ON EMBARQUEMENT
FOR EACH ROW
WHEN NEW.etat_fonctionnement = 'Hors service'
 AND NEW.date_debut_hs IS NOT NULL
 AND date(NEW.date_debut_hs) <= date('now', '-30 days')
BEGIN
    INSERT INTO LOG_ALERTES (id_satellite, ref_instrument, message)
    VALUES (NEW.id_satellite, NEW.ref_instrument,
            'RG-I04 : instrument Hors service depuis plus de 30 jours, inspection du satellite requise');
END""",
}


def creer_triggers():
    """Cree T01..T07 (idempotent grace aux DROP IF EXISTS)."""
    if SUPPRIMER_ANCIENS_TRIGGERS:
        for nom in ANCIENS_TRIGGERS:
            ecrire(f"DROP TRIGGER IF EXISTS {nom}")
    ecrire("""CREATE TABLE IF NOT EXISTS LOG_ALERTES (
                id_alerte INTEGER PRIMARY KEY AUTOINCREMENT,
                id_satellite TEXT NOT NULL,
                ref_instrument TEXT NOT NULL,
                message TEXT NOT NULL,
                date_alerte TEXT NOT NULL DEFAULT (datetime('now')))""")
    for code, sql in TRIGGERS.items():
        nom = sql.split()[2]
        ecrire(f"DROP TRIGGER IF EXISTS {nom}")
        ecrire(sql)
        print(f"Trigger {code} cree : {nom}")


def tester(titre, sql, args=(), attendu=""):
    """Lance un INSERT/UPDATE de test et affiche l'erreur (ou l'acceptation)."""
    print(f"\n-- {titre}")
    print(f"   Resultat attendu : {attendu}")
    try:
        ecrire(sql, args)
        print("   Obtenu           : ACCEPTE (aucune erreur)")
    except Exception as e:
        print(f"   Obtenu           : BLOQUE -> {str(e).splitlines()[0]}  | valeurs : {args}")


def partie_2():
    print("\n===== PARTIE 2 : TRIGGERS =====")
    # --- T01 ---
    tester("T01 erreur : SAT-005 (Desorbite) -> mission",
           "INSERT INTO PARTICIPATION VALUES (?,?,?)",
           ("SAT-005", "MSN-ARC-2023", "Satellite secondaire"),
           "ERREUR RG-S06 (satellite SAT-005 desorbite)")
    tester("T01 valide : SAT-003 -> MSN-AMA-2023",
           "INSERT INTO PARTICIPATION VALUES (?,?,?)",
           ("SAT-003", "MSN-AMA-2023", "Satellite secondaire"), "ACCEPTE")
    # --- T02 ---
    tester("T02 erreur : fenetre pour SAT-005 (Desorbite)",
           "INSERT INTO FENETRE_COM (datetime_debut,duree,elevation_max,statut,id_satellite,code_station) VALUES (?,?,?,?,?,?)",
           ("2024-05-01 10:00:00", 300, 50.0, "Planifiee", "SAT-005", "GS-KIR-01"),
           "ERREUR RG-S06 (SAT-005 desorbite)")
    # --- T03 ---
    tester("T03 erreur : AIS-01 deja embarque sur SAT-004, on le met sur SAT-001",
           "INSERT INTO EMBARQUEMENT (id_satellite,ref_instrument,date_integration,date_retrait,etat_fonctionnement,date_debut_hs) VALUES (?,?,?,?,?,?)",
           ("SAT-001", "AIS-01", "2024-02-01", None, "Nominal", None),
           "ERREUR RG-I03 (instrument deja embarque ailleurs)")
    tester("T03 valide : CAM-HR-02 sur SAT-003 du 10/09/2023 au 01/12/2023 (avant son arrivee sur SAT-004)",
           "INSERT INTO EMBARQUEMENT (id_satellite,ref_instrument,date_integration,date_retrait,etat_fonctionnement,date_debut_hs) VALUES (?,?,?,?,?,?)",
           ("SAT-003", "CAM-HR-02", "2023-09-10", "2023-12-01", "Nominal", None),
           "ACCEPTE (periode sans chevauchement avec SAT-004)")
    # --- T04 ---
    tester("T04 erreur : chevauche la fenetre 14:32-14:39 de SAT-001",
           "INSERT INTO FENETRE_COM (datetime_debut,duree,elevation_max,statut,id_satellite,code_station) VALUES (?,?,?,?,?,?)",
           ("2024-03-15 14:35:00", 300, 55.0, "Planifiee", "SAT-001", "GS-KIR-01"),
           "ERREUR RG-F02 (chevauchement pour SAT-001)")
    tester("T04 valide : SAT-001 le 16/03 a 18:00",
           "INSERT INTO FENETRE_COM (datetime_debut,duree,elevation_max,statut,id_satellite,code_station) VALUES (?,?,?,?,?,?)",
           ("2024-03-16 18:00:00", 300, 55.0, "Planifiee", "SAT-001", "GS-KIR-01"), "ACCEPTE")
    # --- T05 ---
    tester("T05 erreur : station GS-TLS-01 deja occupee 09:00-09:05 (SAT-004)",
           "INSERT INTO FENETRE_COM (datetime_debut,duree,elevation_max,statut,id_satellite,code_station) VALUES (?,?,?,?,?,?)",
           ("2024-03-16 09:02:00", 100, 40.0, "Planifiee", "SAT-002", "GS-TLS-01"),
           "ERREUR RG-F03 (chevauchement pour la station)")
    tester("T05 valide : SAT-002 sur GS-TLS-01 le 17/03",
           "INSERT INTO FENETRE_COM (datetime_debut,duree,elevation_max,statut,id_satellite,code_station) VALUES (?,?,?,?,?,?)",
           ("2024-03-17 10:00:00", 200, 40.0, "Planifiee", "SAT-002", "GS-TLS-01"), "ACCEPTE")
    # --- T06 ---
    tester("T06 erreur : SAT-001 -> MSN-AIS-2024 (Terminee)",
           "INSERT INTO PARTICIPATION VALUES (?,?,?)",
           ("SAT-001", "MSN-AIS-2024", "Satellite primaire"),
           "ERREUR RG-M04 (mission terminee)")
    # --- T07 bonus ---
    tester("T07 bonus : CAM-HR-02 de SAT-004 passe Hors service depuis 2024-01-01",
           "UPDATE EMBARQUEMENT SET etat_fonctionnement='Hors service', date_debut_hs='2024-01-01' "
           "WHERE id_satellite='SAT-004' AND ref_instrument='CAM-HR-02'",
           (), "ACCEPTE + 1 ligne ajoutee dans LOG_ALERTES")
    print("   LOG_ALERTES :", lire("SELECT id_satellite, ref_instrument, message FROM LOG_ALERTES"))


# =====================================================================
# PARTIE 3 - SERVICES (procedures stockees -> fonctions Python)
# Les "parametres OUT" deviennent la valeur retournee.
# =====================================================================
def _existe(sql, args):
    return lire(sql, args)[0][0] > 0


def _chevauchement(colonne, valeur, debut, duree):
    """Nombre de fenetres existantes qui chevauchent [debut, debut+duree]."""
    return lire(f"""SELECT COUNT(*) FROM FENETRE_COM f
                    WHERE f.{colonne} = ?
                      AND datetime(f.datetime_debut) < datetime(?, '+' || ? || ' seconds')
                      AND datetime(?) < datetime(f.datetime_debut, '+' || f.duree || ' seconds')""",
                (valeur, debut, duree, debut))[0][0]


def planifier_fenetre_communication(p_id_satellite, p_code_station,
                                    p_datetime_debut, p_duree, p_elevation_max):
    """S01 : cree une fenetre 'Planifiee'. Retourne l'id genere, ou -1 en cas d'echec."""
    sat = lire("SELECT statut FROM SATELLITE WHERE id_satellite = ?", (p_id_satellite,))
    if not sat:
        print(f"Refus : satellite {p_id_satellite} inexistant"); return -1
    if sat[0][0] == "Desorbite":
        print(f"Refus : satellite {p_id_satellite} desorbite (RG-S06)"); return -1
    sta = lire("SELECT statut FROM STATION_SOL WHERE code_station = ?", (p_code_station,))
    if not sta:
        print(f"Refus : station {p_code_station} inexistante"); return -1
    if sta[0][0] != "Active":
        print(f"Refus : station {p_code_station} non active ({sta[0][0]}) (RG-G03)"); return -1
    if not (1 <= p_duree <= 900):
        print(f"Refus : duree {p_duree}s hors de [1, 900] (RG-F04)"); return -1
    if _chevauchement("id_satellite", p_id_satellite, p_datetime_debut, p_duree):
        print(f"Refus : chevauchement pour le satellite {p_id_satellite} (RG-F02)"); return -1
    if _chevauchement("code_station", p_code_station, p_datetime_debut, p_duree):
        print(f"Refus : chevauchement pour la station {p_code_station} (RG-F03)"); return -1
    try:
        ecrire("""INSERT INTO FENETRE_COM (datetime_debut, duree, elevation_max, statut, id_satellite, code_station)
                  VALUES (?, ?, ?, 'Planifiee', ?, ?)""",
               (p_datetime_debut, p_duree, p_elevation_max, p_id_satellite, p_code_station))
    except Exception as e:
        print("Refus (base) :", str(e).splitlines()[0]); return -1
    return lire("SELECT last_insert_rowid()")[0][0]


def assigner_satellite_mission(p_id_satellite, p_id_mission, p_role):
    """S02 : assigne un satellite a une mission. Retourne 1 (succes) ou 0 (refus)."""
    sat = lire("SELECT statut FROM SATELLITE WHERE id_satellite = ?", (p_id_satellite,))
    if not sat:
        print(f"Refus : satellite {p_id_satellite} inexistant"); return 0
    if sat[0][0] == "Desorbite":
        print(f"Refus : satellite {p_id_satellite} desorbite (RG-S06)"); return 0
    mis = lire("SELECT statut_mission FROM MISSION WHERE id_mission = ?", (p_id_mission,))
    if not mis:
        print(f"Refus : mission {p_id_mission} inexistante"); return 0
    if mis[0][0] == "Terminee":
        print(f"Refus : mission {p_id_mission} est Terminee (RG-M04)"); return 0
    if _existe("SELECT COUNT(*) FROM PARTICIPATION WHERE id_satellite=? AND id_mission=?",
               (p_id_satellite, p_id_mission)):
        print(f"Refus : {p_id_satellite} participe deja a {p_id_mission}"); return 0
    try:
        ecrire("INSERT INTO PARTICIPATION (id_satellite, id_mission, role_satellite) VALUES (?,?,?)",
               (p_id_satellite, p_id_mission, p_role))
    except Exception as e:
        print("Refus (base) :", str(e).splitlines()[0]); return 0
    return 1


def desorbiter_satellite(p_id_satellite):
    """S03 : passe le satellite en 'Desorbite', annule ses fenetres 'Planifiee'.
    Retourne le nombre d'actions (fenetres annulees + participations actives), ou -1."""
    sat = lire("SELECT statut FROM SATELLITE WHERE id_satellite = ?", (p_id_satellite,))
    if not sat:
        print(f"Refus : satellite {p_id_satellite} inexistant"); return -1
    if sat[0][0] == "Desorbite":
        print(f"Refus : satellite {p_id_satellite} deja desorbite"); return -1
    nb_fen = lire("SELECT COUNT(*) FROM FENETRE_COM WHERE id_satellite=? AND statut='Planifiee'",
                  (p_id_satellite,))[0][0]
    nb_part = lire("""SELECT COUNT(*) FROM PARTICIPATION p JOIN MISSION m ON m.id_mission = p.id_mission
                      WHERE p.id_satellite = ? AND m.statut_mission = 'Active'""",
                   (p_id_satellite,))[0][0]
    try:
        # transaction unique : BEGIN ... commit() (valide tout ou leve l'erreur)
        conn.execute("BEGIN")
        conn.execute("UPDATE SATELLITE SET statut = 'Desorbite' WHERE id_satellite = ?", (p_id_satellite,))
        conn.execute("UPDATE FENETRE_COM SET statut = 'Echouee' WHERE id_satellite = ? AND statut = 'Planifiee'",
                     (p_id_satellite,))
        conn.commit()
    except Exception as e:
        try: conn.execute("ROLLBACK"); conn.commit()
        except Exception: pass
        print("Echec, annule :", str(e).splitlines()[0]); return -1
    return nb_fen + nb_part


def rapport_activite_satellite(p_id_satellite):
    """S04 : retourne (nb_fenetres, volume_total, nb_missions, nb_instruments)."""
    nb_fen, vol = lire("""SELECT COUNT(*), COALESCE(SUM(volume_donnees),0) FROM FENETRE_COM
                           WHERE id_satellite = ?""", (p_id_satellite,))[0]
    nb_mis = lire("SELECT COUNT(*) FROM PARTICIPATION WHERE id_satellite = ?", (p_id_satellite,))[0][0]
    # tous les instruments passes par le satellite (retires inclus) -> SAT-001 = 2 comme attendu
    nb_ins = lire("SELECT COUNT(*) FROM EMBARQUEMENT WHERE id_satellite = ?", (p_id_satellite,))[0][0]
    return nb_fen, round(vol, 2), nb_mis, nb_ins


def partie_3():
    print("\n===== PARTIE 3 : SERVICES =====")
    print("S01 ok     :", planifier_fenetre_communication("SAT-003", "GS-TLS-01", "2024-04-01 10:00:00", 480, 62.5),
          "(attendu : nouvel id de fenetre)")
    print("S01 refus  :", planifier_fenetre_communication("SAT-005", "GS-TLS-01", "2024-04-02 10:00:00", 300, 50.0),
          "(attendu : -1, desorbite)")
    print("S01 refus  :", planifier_fenetre_communication("SAT-001", "GS-SGP-01", "2024-04-02 10:00:00", 300, 50.0),
          "(attendu : -1, station en maintenance)")
    print("S01 refus  :", planifier_fenetre_communication("SAT-001", "GS-KIR-01", "2024-04-02 10:00:00", 1000, 50.0),
          "(attendu : -1, duree > 900)")
    print("S01 refus  :", planifier_fenetre_communication("SAT-001", "GS-KIR-01", "2024-03-15 14:35:00", 200, 50.0),
          "(attendu : -1, chevauchement)")
    print("S02 ok     :", assigner_satellite_mission("SAT-002", "MSN-ARC-2023", "Satellite de secours"),
          "(attendu : 1)")
    print("S02 refus  :", assigner_satellite_mission("SAT-001", "MSN-AIS-2024", "Satellite primaire"),
          "(attendu : 0, mission Terminee)")
    print("S02 refus  :", assigner_satellite_mission("SAT-002", "MSN-ARC-2023", "Doublon"),
          "(attendu : 0, deja participant)")
    print("S03        :", desorbiter_satellite("SAT-003"),
          "(attendu : 3 = 2 fenetres planifiees + 1 participation active)")
    print("S03 refus  :", desorbiter_satellite("SAT-003"), "(attendu : -1, deja desorbite)")
    print("S04        :", rapport_activite_satellite("SAT-001"),
          "(attendu : (2, 1870.0, 2, 2) -> nb_fenetres, volume_Mo, nb_missions, nb_instruments)")


# =====================================================================
# PARTIE 4 - FONCTIONS F01 a F03
# =====================================================================
def satellite_disponible(p_id_satellite, p_datetime, p_duree):
    """F01 : 1 si aucun chevauchement avec les fenetres du satellite, sinon 0."""
    return 0 if _chevauchement("id_satellite", p_id_satellite, p_datetime, p_duree) else 1


def volume_total_telecharge(p_id_satellite):
    """F02 : volume (Mo) des fenetres 'Realisee' ; 0.0 si aucune (COALESCE)."""
    return float(lire("""SELECT COALESCE(SUM(volume_donnees), 0) FROM FENETRE_COM
                         WHERE id_satellite = ? AND statut = 'Realisee'""", (p_id_satellite,))[0][0])


def age_moyen_flotte():
    """F03 : age moyen (jours) des satellites Operationnels depuis leur lancement."""
    return lire("""SELECT ROUND(AVG(julianday('now') - julianday(date_lancement)), 1)
                   FROM SATELLITE WHERE statut = 'Operationnel'""")[0][0]


def partie_4():
    print("\n===== PARTIE 4 : FONCTIONS =====")
    print("F01 :", satellite_disponible("SAT-001", "2024-03-16 12:00:00", 300), "(attendu : 1, aucune fenetre a cet horaire)")
    print("F01 :", satellite_disponible("SAT-001", "2024-03-15 14:35:00", 200), "(attendu : 0, chevauche la fenetre 14:32-14:39)")
    # NB : l'exemple du sujet (14:40, 200 s) donne 1 avec vos donnees : la fenetre 14:32 dure 420 s et finit a 14:39
    print("F01 :", satellite_disponible("SAT-001", "2024-03-15 14:40:00", 200), "(14:40 = juste apres la fin 14:39 -> 1)")
    for s, att in [("SAT-001", 1870.0), ("SAT-002", 890.0), ("SAT-003", 0.0), ("SAT-004", 0.0), ("SAT-005", 0.0)]:
        print(f"F02 {s} :", volume_total_telecharge(s), f"(attendu : {att})")
    print("F03 :", age_moyen_flotte(), "jours (variable selon la date d'execution)")


# =====================================================================
# MAIN
# =====================================================================
def main():
    # 1) Creation des triggers dans TA vraie base (visibles dans DB Browser)
    ouvrir_base(DB_PATH)
    partie_1()
    creer_triggers()
    fermer_base()

    # 2) Tests des triggers sur une COPIE, pour ne pas modifier tes donnees
    shutil.copyfile(DB_PATH, DB_TEST)
    ouvrir_base(DB_TEST)
    partie_2()
    fermer_base()

    # 3) Copie neuve (donnees d'origine) pour les services et les fonctions
    shutil.copyfile(DB_PATH, DB_TEST)
    ouvrir_base(DB_TEST)
    partie_3()
    partie_4()
    fermer_base()


if __name__ == "__main__":
    main()