// SPDX-License-Identifier: Apache-2.0
// Local TG-8 diagnostic. Rules are supplied by the caller outside the input envelope.
use super::*;
use std::collections::BTreeMap;

fn catalog(source: &str) -> R<BTreeMap<Vec<u8>, V>> {
    let rules = parse_json(source)?;
    let mut index = BTreeMap::new();
    for row in arr(&rules)? {
        let mut keys = vec!["alias", "id", "version", "representation"];
        let rep = txt(get(row, "representation")?)?;
        if let Ok(kind) = get(row, "embedded_cbor") {
            keys.push("embedded_cbor");
            if txt(kind)? == "risk-records" {
                need(txt(get(row, "alias")?)? == "DocBlock", "risk records require DocBlock")?;
            }
            need(rep == "OPAQUE_BSTR" && !txt(kind)?.is_empty(), "embedded CBOR declaration")?;
        }
        if let Ok(lookup) = get(row, "object_lookup") {
            keys.push("object_lookup");
            need(object_codec::is_profile_reference(txt(get(row, "alias")?)?)? &&
                 rep == "OPAQUE_BSTR" && matches!(txt(lookup)?, "EXACT_BYTES" | "LOCATE_ONLY"),
                 "unsupported object lookup declaration")?;
        }
        if let Ok(limits) = get(row, "limits") {
            keys.push("limits");
            need(txt(get(row, "alias")?)? == "ResourceBounds" && txt(get(row, "embedded_cbor")?)? == "uint",
                 "limits require an embedded ResourceBounds uint")?;
            let V::M(rows) = limits else { return Err("limits map".into()); };
            for (path, rule) in rows {
                object_codec::check_bound_path(txt(path)?)?;
                fields(rule, &["metric", "unit", "scope", "inclusive"])?;
                for key in ["metric", "unit", "scope"] {
                    need(!txt(get(rule, key)?)?.is_empty(), "empty measurement attribute")?;
                }
                need(matches!(get(rule, "inclusive")?, V::B(_)), "bound comparison must declare inclusive")?;
            }
        }
        fields(row, &keys)?;
        let id = get(row, "id")?;
        registration::identifier(id, "SCHEMA")?;
        let version = project("semver", get(row, "version")?, true)?;
        need(!txt(get(row, "alias")?)?.is_empty() && !rep.is_empty(), "empty rule")?;
        let key = encode(&V::A(vec![id.clone(), version]))?;
        need(index.insert(key, row.clone()).is_none(), "duplicate external rule")?;
    }
    Ok(index)
}

fn embedded(kind: &str, raw: &[u8]) -> R<V> {
    let value = decode(raw)?;
    validate(kind, &value)?;
    let view = project(kind, &value, false)?;
    let restored = project(kind, &view, true)?;
    validate(kind, &restored)?;
    need(encode(&restored)? == raw, "inner round trip")?;
    Ok(view)
}

pub(super) fn run(source: &str, input: &str) -> R<V> {
    let rule_bytes = unhex(source)?;
    let index = catalog(std::str::from_utf8(&rule_bytes).map_err(|_| "rule UTF-8")?)?;
    let request = decode(&unhex(input)?)?;
    fields(&request, &["schema_lock", "schema_documents", "alias", "value"])?;
    let imports = registration::Imports::for_view(
        get(&request, "schema_lock")?, get(&request, "schema_documents")?
    )?;
    let alias = txt(get(&request, "alias")?)?;
    let value = get(&request, "value")?;
    imports.check(alias, value)?;
    object_codec::profile_import_check(alias, value)?;
    if alias == "PredicateSignature" {
        need(bytes(value)? == profile::DIRECT_SIGNATURE, "SV-04: Direct predicate_signature declaration")?;
    }
    let doc = imports.resolve(alias)?;
    let key = encode(&V::A(vec![get(doc, "id")?.clone(), get(doc, "version")?.clone()]))?;
    let mut result = vec![("carrier_cbor_hex", s(&hex(&encode(value)?)))];
    let (selection, inner) = match index.get(&key) {
        None => ("MISSING_RULE", "NOT_CHECKED"),
        Some(rule) if txt(get(rule, "alias")?)? != alias
            || get(rule, "representation")? != get(doc, "representation")? =>
            ("CONFLICT", "NOT_CHECKED"),
        Some(rule) => match get(rule, "embedded_cbor") {
            Err(_) => ("MATCH", "NOT_DECLARED"),
            Ok(name) => {
                let kind = txt(name)?;
                result.push(("embedded_cbor", name.clone()));
                match kind {
                    "bool" | "uint" | "int" | "text" | "bytes" | "digest" | "instant"
                    | "semver" | "time-range" | "version-range" | "rational" | "text-set" | "risk-records" => {
                        let schema = if kind == "risk-records" { "text-set" } else { kind };
                        match embedded(schema, bytes(value)?) {
                            Ok(view) => {
                                if kind == "risk-records" {
                                    let recorded = arr(&view)?.contains(&s("EXC-IMPL-VALIDATOR"));
                                    result.push(("records_validator_risk", V::B(recorded)));
                                }
                                result.push(("inner_view", view));
                                ("MATCH", "PASS")
                            }
                            Err(_) => ("MATCH", "INVALID"),
                        }
                    }
                    _ => ("MATCH", "UNSUPPORTED"),
                }
            }
        },
    };
    if selection == "MATCH" {
        if let Some(lookup) = index.get(&key).and_then(|rule| get(rule, "object_lookup").ok()) {
            result.push(("object_lookup", lookup.clone()));
        }
    }
    result.push(("rule", s(selection)));
    result.push(("inner", s(inner)));
    Ok(map(result))
}
