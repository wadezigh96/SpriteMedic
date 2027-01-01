def page(items, page_no, per_page=10):
    """Return one 1-based page of items."""
    start = page_no * per_page
    return items[start:start + per_page]
