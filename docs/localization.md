# Mainland Chinese equipment names

The reviewed mappings in `scripts/localization/mainland-equipment-names.json`
identify equipment by game group/number. They use the mainland official item
dictionary and the matching legacy season announcements. Website row indices
are source references, not game item identifiers.

After changing translations, verify the current data with:

```sh
python3 scripts/localization/normalize_mainland_equipment.py --check
```

Without `--check`, this command reapplies the reviewed names to the item JSON
and the English-locale ancient-set BMD, which this Chinese client uses.
The translation overrides also retain these names when merging Chinese data.
The BMD transformation preserves option and class bytes and rebuilds its checksum.

The official dictionary and older set announcements disagree on 帕希/帕西.
This Season 6 client uses the older announcement's 帕西. Reinforced-set
prefixes retain the server's existing distinction from ordinary ancient sets;
later Season X renames are not applied to Season 6.

Replacing these data files takes effect on the next client launch. Damage,
requirements, professions, sockets and set bonuses are unaffected. The stable
legacy client is maintained separately.
