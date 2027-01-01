"""Russian wording that tells the forms of a verb apart in titles, descriptions and headings."""


def form_suffix(reflexive_only=False, passive=False, reflexive=False, pronoun=False,
                negative=False, question=False, feminine=False):
    """Name the form of a verb page, or return '' for the verb's base page."""
    parts = (
        (passive, 'в пассивном залоге (voix passive)'),
        # A reflexive-only verb has no other voice, so its name says enough
        ((reflexive or pronoun) and not reflexive_only, 'в возвратном залоге (voix pronominale)'),
        (negative, 'в отрицательной форме (négation)'),
        (question, 'в вопросительной форме (question)'),
        (feminine, 'в женском роде (féminin)'),
    )
    return ', '.join(text for applies, text in parts if applies)
