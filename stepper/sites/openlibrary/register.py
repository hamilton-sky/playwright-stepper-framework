from pathlib import Path


def register(registry, screenshots_dir=None) -> None:
    from stepper.sites.openlibrary.pages.book_search_action import OLBookSearchPage
    from stepper.sites.openlibrary.pages.book_detail_action import OLBookDetailPage
    from stepper.sites.openlibrary.pages.reading_list_action import OLReadingListPage
    from stepper.sites.openlibrary.pages.login_action import OLLoginPage

    OLBookSearchPage.register(registry)
    OLBookDetailPage.register(registry, screenshots_dir=screenshots_dir or Path("artifacts/screenshots"))
    OLReadingListPage.register(registry)
    OLLoginPage.register(registry)
