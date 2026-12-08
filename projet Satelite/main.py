import unicodedata
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError

# ==========================================
# 1. CONNEXION A LA BASE DE DONNEES
# ==========================================

chemin_db = Path("Base_de_données_Flavio_Projet_phase2.db").resolve()

if not chemin_db.exists():
    raise FileNotFoundError(f"Base de données introuvable : {chemin_db}")

engine = create_engine(f"sqlite:///{chemin_db}")


# Activation obligatoire des clés étrangères à chaque connexion SQLite
@event.listens_for(engine, "connect")
def activer_cles_etrangeres(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()


print("Connexion à la base réussie !")


# ==========================================
# 2. DETECTION DE L'ORTHOGRAPHE DU STATUT
# ==========================================

def normaliser(texte):
    """Minuscules + suppression des accents : 'Désorbité' -> 'desorbite'."""
    texte = unicodedata.normalize("NFD", texte)
    return "".join(c for c in texte if unicodedata.category(c) != "Mn").lower()


with engine.connect() as connexion:
    statuts = [ligne[0] for ligne in connexion.execute(
        text("SELECT DISTINCT statut FROM SATELLITE WHERE statut IS NOT NULL")
    )]

print("Statuts présents dans la base :", statuts)

statut_desorbite = next((s for s in statuts if normaliser(s) == "desorbite"), None)

if statut_desorbite is None:
    # Aucun satellite désorbité pour l'instant : on prend l'orthographe du sujet
    statut_desorbite = "Désorbité"
    print("Aucun satellite désorbité trouvé, statut utilisé :", statut_desorbite)
else:
    print("Statut désorbité détecté :", statut_desorbite)


# ==========================================
# 3. CREATION DU TRIGGER T01
# ==========================================

# Le statut vient de la base (pas de saisie utilisateur) ; on double les apostrophes par sécurité.
statut_sql = statut_desorbite.replace("'", "''")

trigger_t01 = f"""
CREATE TRIGGER trg_T01_satellite_desorbite
BEFORE INSERT ON PARTICIPATION
FOR EACH ROW
WHEN EXISTS (
    SELECT 1
    FROM SATELLITE
    WHERE id_satellite = NEW.id_satellite
      AND statut = '{statut_sql}'
)
BEGIN
    SELECT RAISE(ABORT, 'Insertion refusee : le satellite est desorbite');
END;
"""

try:
    with engine.begin() as connexion:
        connexion.exec_driver_sql("DROP TRIGGER IF EXISTS trg_T01_satellite_desorbite")
        connexion.exec_driver_sql(trigger_t01)
    print("Trigger T01 créé avec succès !")
except SQLAlchemyError as erreur:
    print("Erreur lors de la création du trigger :")
    print(erreur)


# ==========================================
# 4. TEST DU TRIGGER T01
# ==========================================

try:
    with engine.connect() as connexion:

        # Un satellite désorbité (au lieu d'un id écrit en dur)
        satellite = connexion.execute(
            text("SELECT id_satellite FROM SATELLITE WHERE statut = :s LIMIT 1"),
            {"s": statut_desorbite},
        ).first()

        # Une mission existante
        mission = connexion.execute(
            text("SELECT id_mission FROM MISSION LIMIT 1")
        ).first()

        if satellite is None:
            print("Aucun satellite désorbité dans la base : test non effectué.")
        elif mission is None:
            print("Aucune mission dans la base : test non effectué.")
        else:
            try:
                connexion.execute(
                    text("""
                        INSERT INTO PARTICIPATION
                        (id_satellite, id_mission, role_satellite)
                        VALUES (:satellite, :mission, :role)
                    """),
                    {
                        "satellite": satellite.id_satellite,
                        "mission": mission.id_mission,
                        "role": "Satellite secondaire",
                    },
                )
                print("ERREUR : l'insertion aurait dû être bloquée.")

            except SQLAlchemyError as erreur:
                print("Test réussi : insertion bloquée !")
                print("Message :", erreur.orig)

            finally:
                # Annule l'insertion éventuelle pour garder la base intacte
                connexion.rollback()

except SQLAlchemyError as erreur:
    print("Erreur pendant le test :", erreur)


# ==========================================
# 5. VERIFICATION DE LA CREATION DU TRIGGER
# ==========================================

with engine.connect() as connexion:
    resultat = connexion.execute(
        text("""
            SELECT name
            FROM sqlite_master
            WHERE type = 'trigger'
              AND name = 'trg_T01_satellite_desorbite'
        """)
    ).first()

    if resultat:
        print("Vérification : trigger T01 présent dans la base.")
    else:
        print("Le trigger T01 n'a pas été trouvé.")


# ==========================================
# 6. FERMETURE
# ==========================================

engine.dispose()
print("Fin du programme.")