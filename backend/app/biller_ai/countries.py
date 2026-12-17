"""The countries (opcos) an operation can target, and the names people use for them."""

# code: (name, currency, other names)
OPCOS = {
    'CD': ('DR Congo', 'CDF', ('drc', 'dr congo', 'democratic republic of congo', 'democratic republic of the congo', 'democratic congo', 'congo kinshasa', 'kinshasa')),
    'CG': ('Congo Brazzaville', 'XAF', ('congo b', 'congo brazzaville', 'republic of congo', 'republic of the congo', 'brazzaville')),
    'GA': ('Gabon', 'XAF', ()),
    'KE': ('Kenya', 'KES', ()),
    'MG': ('Madagascar', 'MGA', ()),
    'MW': ('Malawi', 'MWK', ()),
    'NE': ('Niger', 'XOF', ()),
    'NG': ('Nigeria', 'NGN', ()),
    'RW': ('Rwanda', 'RWF', ()),
    'SC': ('Seychelles', 'SCR', ()),
    'TD': ('Chad', 'XAF', ('tchad',)),
    'TZ': ('Tanzania', 'TZS', ()),
    'UG': ('Uganda', 'UGX', ()),
    'ZM': ('Zambia', 'ZMW', ()),
}


def name(opco):
    return OPCOS[opco][0]


def spoken():
    """Every way to say a country, longest first so “congo brazzaville” wins over shorter names."""
    words = [(alias, code) for code, (label, _, others) in OPCOS.items() for alias in (label.lower(), code.lower(), *others)]
    return sorted(words, key=lambda pair: -len(pair[0]))
