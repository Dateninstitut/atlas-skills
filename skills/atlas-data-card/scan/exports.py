"""What the exports of other systems hold: pull requests, tickets, chat messages and customer records, each counted once.

An export is told by its columns or fields, see scripts/measures.py. Only short checksums of identifiers are compared here."""
from collections import Counter, defaultdict

from measures import day_of


def _parts(text):
    return [text[k:k + 8] for k in range(0, len(text), 8)]


class Exports:
    def __init__(self):
        self.kinds = {}                         # first position of a file: pulls, tickets, chat or customers
        self.days = {}                          # (channel, file name): messages
        self.loose, self.named = Counter(), defaultdict(set)    # records without an identifier, and the identifiers of the others
        self.pulls = defaultdict(set)           # pull request: the tickets it names
        self.reviewed, self.said = None, set()  # pull requests with a review; what the messages name
        self.spans = {}                         # kind: [first day, last day]

    def add(self, first, found, place, name):
        """Add one export. A record, or the day of a channel, that another export repeats counts once."""
        kind, names, span = found['kind'], _parts(found.get('names', '')), found.get('span')
        self.kinds[first] = 'pulls' if kind == 'reviews' else kind
        if 'reviewed' in found:
            self.reviewed = (self.reviewed or set()).union(_parts(found['reviewed']))
        if kind == 'reviews':
            return
        if kind == 'chat':
            name = name.lower()
            channel = place.rpartition('/')[2].lower() if name.endswith('.json') or name == '_chat.txt' else name
            self.days[channel, name] = max(found['number'], self.days.get((channel, name), 0))
            self.said.update(_parts(found.get('said', '')))
            day = day_of(name)
            span = [day, day] if day else None
        elif names:
            self.named[kind].update(names)
            for pull, links in zip(names, found.get('links', ())):
                self.pulls[pull].update(_parts(links))
        else:
            self.loose[kind] += found['number']
        if span:
            before = self.spans.setdefault(kind, span)
            self.spans[kind] = [min(before[0], span[0]), max(before[1], span[1])]

    def number(self, kind):
        return sum(self.days.values()) if kind == 'chat' else self.loose[kind] + len(self.named[kind])

    @property
    def channels(self):
        return len({channel for channel, _ in self.days})

    def linked(self):
        """How many pull requests have a review, name a ticket, and are named in a message, by themselves or by their ticket.
        None where the exports cannot tell."""
        pulls, tickets = self.pulls, self.named['tickets']
        if not pulls or self.loose['pulls']:
            return None, None, None
        with_ticket = {pull: links & tickets for pull, links in pulls.items()}
        return (None if self.reviewed is None else len(self.reviewed & pulls.keys()), sum(map(bool, with_ticket.values())) if tickets else None,
                sum(pull in self.said or not self.said.isdisjoint(links) for pull, links in with_ticket.items()) if self.days else None)
