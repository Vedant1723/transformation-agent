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

# code: (dialling code, three letters, number of the country, number of the currency, time zone, hours ahead of UTC). ISO 3166, ISO 4217, IANA.
FACTS = {
    'CD': ('243', 'COD', '180', '976', 'Africa/Kinshasa', 1),
    'CG': ('242', 'COG', '178', '950', 'Africa/Brazzaville', 1),
    'GA': ('241', 'GAB', '266', '950', 'Africa/Libreville', 1),
    'KE': ('254', 'KEN', '404', '404', 'Africa/Nairobi', 3),
    'MG': ('261', 'MDG', '450', '969', 'Indian/Antananarivo', 3),
    'MW': ('265', 'MWI', '454', '454', 'Africa/Blantyre', 2),
    'NE': ('227', 'NER', '562', '952', 'Africa/Niamey', 1),
    'NG': ('234', 'NGA', '566', '566', 'Africa/Lagos', 1),
    'RW': ('250', 'RWA', '646', '646', 'Africa/Kigali', 2),
    'SC': ('248', 'SYC', '690', '690', 'Indian/Mahe', 4),
    'TD': ('235', 'TCD', '148', '950', 'Africa/Ndjamena', 1),
    'TZ': ('255', 'TZA', '834', '834', 'Africa/Dar_es_Salaam', 3),
    'UG': ('256', 'UGA', '800', '800', 'Africa/Kampala', 3),
    'ZM': ('260', 'ZMB', '894', '967', 'Africa/Lusaka', 2),
}


def name(opco):
    return OPCOS[opco][0]


def spoken():
    """Every way to say a country, longest first so “congo brazzaville” wins over shorter names."""
    words = [(alias, code) for code, (label, _, others) in OPCOS.items() for alias in (label.lower(), code.lower(), *others)]
    return sorted(words, key=lambda pair: -len(pair[0]))
