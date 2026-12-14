"""Ne rendre visible qu'un fichier complet, y compris si le NAS a plusieurs volumes."""
import os
import shutil
import tempfile


def ecrire(destination, contenu, mode=0o644):
    if destination.is_symlink():
        raise ValueError("Lien symbolique refusé")
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".meteo-", delete=False) as fichier:
        try:
            if isinstance(contenu, bytes):
                fichier.write(contenu)
            else:
                with contenu.open("rb") as source:
                    shutil.copyfileobj(source, fichier, length=65536)
            fichier.flush()
            fichier.close()
            os.chmod(fichier.name, mode)
            os.replace(fichier.name, destination)
        finally:
            try:
                os.unlink(fichier.name)
            except FileNotFoundError:
                pass
