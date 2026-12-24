// Only for the disposable design preview. No browser storage is shared
// with the standard Pages demo and a reload resets the sample data.
final _reviewValues = <String, String>{};

String? readDemoValue(String key) => _reviewValues[key];

void writeDemoValue(String key, String value) {
  _reviewValues[key] = value;
}

void removeDemoValue(String key) {
  _reviewValues.remove(key);
}
