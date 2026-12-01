# sites/openlibrary — Stepper action modules that wire poms/openLibrary into the ActionRegistry.
# These files belong to the glue layer, not the POM layer.

#: OpenLibrary keeps its logged-in session between runs (the storage state is
#: saved under this site's artifacts/). Other sites log in fresh each run.
PERSIST_SESSION = True
