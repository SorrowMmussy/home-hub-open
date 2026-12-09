"""Word lists for the story matcher. Data only: change a list here, not the code.

Pure: three tuples of plain words, each kept sorted and free of doubles (the tests check it).
:mod:`homehub_trading.contrarian.matcher` is the only reader.

- ``AMBIGUOUS_NAMES``: everyday English words that are also company names, lower case. A
  company whose name is one of these alone ("Target", "Gap", "Block") is linked to a story only
  when a finance word stands in the same text or when stronger evidence (a ``$TICKER``) is there.
- ``COMMON_WORD_TICKERS``: tickers that are everyday words or headline shorthand, upper case
  ("ALL", "NOW", "CEO"). A bare ticker from this list never counts; ``$NOW`` still does.
- ``FINANCE_WORDS``: the words that show a story talks about a company as an investment, lower
  case: ten words and their plain other forms, and "cfo" next to "ceo" (the same signal).

To add a word, put it in its place in the alphabet.
"""


def _words(block: str) -> tuple[str, ...]:
    return tuple(block.split())


AMBIGUOUS_NAMES: tuple[str, ...] = _words(
    """
affirm alaska align ally amazon ambition american anchor anthem apex apollo apple archer ares
arrow aspen atlas aurora avalon avenue badger banner bark baron beacon beam bill bison blend
block bloom bolt booking box bridge bright brink buckle bumble cable cadence canopy canvas capri
carbon cardinal carnival carrier castle catalyst caterpillar cedar celsius central century
champion chart chase chevron choice circle citizens clarity clear clover coach coast comet
compass concord constellation cooper copper core cornerstone corona crane crest cricket crown
darling dash dawn delta discover dollar domain dominion domino dover dream drive dune dynamic
eagle echo edge edison elastic element ember emerson empire encore energy enterprise envoy epic
equinox equity essential ever evolve exact express fathom first five flex flow fluent focus ford
fortune forward fossil fox freedom fresh frontier gap garden gates general genesis glacier globe
gold granite green grid guardian guess guild harbor harmony hawk hearth heritage hill horizon
hub hunt icon ideal impact independence innovative insight integral intrepid iris juniper karat
key kite knight ladder lake landmark latch leap legacy lemonade liberty life light link live
local loop lucid lumber magnolia main maple marathon marine match matrix medallion mercury
meridian meta method mission model modern monarch monster moon mosaic motion national navigator
nest next noble north nova oasis olympic omega one onto open opera option oracle orange orbital
orchid origin oscar outset owl pacific palm paragon park path patriot peak pegasus perimeter
phoenix pilgrim pilot pinnacle pioneer pivotal planet point polaris pool post premier prime
progress progressive prospect pulse pure quantum quest radiant range rapid realty red reef regal
regency relay remark republic resolute ring rise river rock rocket root rover royal rush sabre
safe saga sage sail science scout seal select sentinel seven shake shell shift shore signet
silver simply sky slack smart snap snow solid sonic sound source south southern southwest spark
spire spirit spring sprint sprout square stag standard staples star state steel stem stone
stride subway summit sun sunrise super switch symbol synergy talent tapestry target tempo terra
tide timber titan toast toll topaz torch toro tower trade travelers tribune trinity triumph true
trust union united unity universal upstart valley valor value vector velocity venture vertex
vertical victory view viking village virgin visa vista vital vivid voyager vulcan wave weave
west western whirlpool wing wish wolf wolverine world yeti zenith zeta zoom
    """
)

COMMON_WORD_TICKERS: tuple[str, ...] = _words(
    """
ADD AGO AIM AIR ALL AND ANY APP ARE ARM ART ASK BAD BALL BAN BAR BEAT BEST BET BID BIG BILL BIT
BOOT BOSS BOX BUD BUT BUY CAKE CALL CAN CAP CAR CASH CAT CEO CFO CHEF COIN COO COOK COST CPI CTO
CUBE CUT CUTS DASH DAY DEAL DEBT DIP DISH DOC DOG DOW DROP DUE EARN EAT EDGE EDIT ELSE END EPS
ETF EUR EVER EYE FAST FAT FDA FED FEE FILE FIRM FIT FIVE FIX FLOW FLY FOLD FOR FORM FOUR FOX
FREE FTC FUN FUND GAIN GAP GAS GBP GDP GET GOLD GOOD GOT GROW HAS HEAR HIGH HIT HOG HOLD HOME
HOPE HOT HOW HUM ICE IPO IRS ITS JACK JOB JOBS JOE JPY KEY KIDS KIND LAND LAW LAZY LEAD LIFE
LINE LIVE LOAN LOSS LOVE LOW MAIN MAN MAR MASS MAT MAX MEET MET MIN MIND MOD NET NEW NEXT NICE
NOT NOW OIL OLD ONE OPEN OUR OUT OWN PAY PCE PEAK PLAN PLAY PLUG POOL POST PPI PUMP RACE RARE
RATE REAL RIDE RIG RISE RISK ROCK ROLL ROOT RUN SAFE SAIL SALE SAVE SAY SAYS SEC SEE SELL SET
SHOP SIX SKY SNAP SNOW SOLO SON SPOT STAY STEP SUN TAX TEAM TECH TELL TEN THE TOP TOPS TOWN TREE
TRIP TRUE TRUST TWO UNIT UPS USA USD USE VERY WAR WAS WAVE WAY WEAK WEEK WELL WHO WHY WIN WING
WISH WOLF WORK WOW YEAR YOU
    """
)

FINANCE_WORDS: tuple[str, ...] = _words(
    """
ceo cfo corp earnings guidance inc investor investors quarter quarterly revenue revenues shareholder
shareholders shares stock stocks
    """
)
