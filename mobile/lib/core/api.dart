import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

class ApiException implements Exception {
  final String message;
  final int? status;

  /// Decoded JSON body of the error response (e.g. the duplicate-client list).
  final dynamic data;

  ApiException(this.message, {this.status, this.data});

  @override
  String toString() => message;
}

List<Map<String, dynamic>> asMapList(dynamic data) {
  if (data is! List) return [];
  return data.map((e) => Map<String, dynamic>.from(e as Map)).toList();
}

Map<String, dynamic> asMap(dynamic data) {
  if (data is Map) return Map<String, dynamic>.from(data);
  return {};
}

/// A file chosen on the device, ready to be uploaded.
class UploadFile {
  final String name;
  final Uint8List bytes;
  const UploadFile(this.name, this.bytes);
}

class Api {
  Api._();
  static final Api instance = Api._();

  // Backend URL.
  // Default = Render (works for APK + Vercel web).
  // Local testing:  flutter run --dart-define=API_URL=http://10.0.2.2:8000
  //                 (10.0.2.2 = Android emulator -> your PC; web/desktop: http://127.0.0.1:8000)
  static const String _envUrl = String.fromEnvironment('API_URL');
  static const String _productionUrl =
      'https://office-tracker-app-u6j7.onrender.com';

  static String get baseUrl {
    final url = _envUrl.isNotEmpty ? _envUrl : _productionUrl;
    return url.endsWith('/') ? url.substring(0, url.length - 1) : url;
  }

  String? token;
  int? userId;
  String? role;
  void Function()? onUnauthorized;

  /// Wakes a sleeping server (Render's free plan stops it after ~15 min idle and
  /// the first request then takes 30-60 s). Called when the app opens, so the
  /// server is already awake by the time the user has typed the password.
  /// Fire-and-forget: never throws.
  Future<void> warmUp() async {
    try {
      await http
          .get(Uri.parse('$baseUrl/api/health/'))
          .timeout(const Duration(seconds: 90));
    } catch (_) {}
  }

  Future<dynamic> get(String path, {Map<String, String>? query}) =>
      _send('GET', path, query: query);

  Future<dynamic> post(String path, [Object? body]) =>
      _send('POST', path, body: body);

  Future<dynamic> patch(String path, Object body) =>
      _send('PATCH', path, body: body);

  Future<dynamic> delete(String path) =>
      _send('DELETE', path);

  /// Multipart upload (documents). [fieldName] may repeat for several files.
  /// Use method 'PATCH' to replace a file on an existing record.
  Future<dynamic> upload(
    String path, {
    String method = 'POST',
    Map<String, String> fields = const {},
    required List<UploadFile> files,
    String fieldName = 'file',
  }) async {
    final normalizedPath = path.startsWith('/') ? path : '/$path';
    final req = http.MultipartRequest(method, Uri.parse('$baseUrl$normalizedPath'));
    req.headers['Accept'] = 'application/json';
    if (token != null) req.headers['Authorization'] = 'Token $token';
    req.fields.addAll(fields);
    for (final f in files) {
      req.files.add(http.MultipartFile.fromBytes(fieldName, f.bytes, filename: f.name));
    }
    late http.Response res;
    try {
      final streamed = await req.send().timeout(const Duration(seconds: 120));
      res = await http.Response.fromStream(streamed);
    } catch (e) {
      throw ApiException(
        'Upload failed - could not reach the server ($baseUrl).\n'
        'Check your internet connection. (${e.runtimeType})',
      );
    }
    dynamic data;
    if (res.bodyBytes.isNotEmpty) {
      try {
        data = jsonDecode(utf8.decode(res.bodyBytes));
      } catch (_) {
        data = null;
      }
    }
    if (res.statusCode >= 200 && res.statusCode < 300) return data;
    if (res.statusCode == 401 && token != null) onUnauthorized?.call();
    throw ApiException(_message(data, res.statusCode), status: res.statusCode, data: data);
  }

  /// GET a binary response (e.g. a screenshot) with the login token.
  Future<Uint8List> getBytes(String path) async {
    final normalizedPath = path.startsWith('/') ? path : '/$path';
    final uri = Uri.parse('$baseUrl$normalizedPath');
    final headers = <String, String>{
      if (token != null) 'Authorization': 'Token $token',
    };
    late http.Response res;
    try {
      res = await http
          .get(uri, headers: headers)
          .timeout(const Duration(seconds: 60));
    } catch (e) {
      throw ApiException('Server-ku connect aagala ($baseUrl).');
    }
    if (res.statusCode == 401 && token != null) onUnauthorized?.call();
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw ApiException('Request failed (${res.statusCode})',
          status: res.statusCode);
    }
    return res.bodyBytes;
  }

  Future<dynamic> _send(
    String method,
    String path, {
    Object? body,
    Map<String, String>? query,
  }) async {
    final normalizedPath = path.startsWith('/') ? path : '/$path';

    var uri = Uri.parse('$baseUrl$normalizedPath');

    if (query != null && query.isNotEmpty) {
      uri = uri.replace(queryParameters: query);
    }

    final headers = <String, String>{
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    };

    if (token != null) {
      headers['Authorization'] = 'Token $token';
    }

    final encoded = body == null ? null : jsonEncode(body);

    late http.Response res;

    try {
      switch (method) {
        case 'POST':
          res = await http
              .post(uri, headers: headers, body: encoded)
              .timeout(const Duration(seconds: 60));
          break;

        case 'PATCH':
          res = await http
              .patch(uri, headers: headers, body: encoded)
              .timeout(const Duration(seconds: 60));
          break;

        case 'DELETE':
          res = await http
              .delete(uri, headers: headers)
              .timeout(const Duration(seconds: 60));
          break;

        default:
          res = await http
              .get(uri, headers: headers)
              .timeout(const Duration(seconds: 60));
      }
    } catch (e) {
      throw ApiException(
        'Server-ku connect aagala ($baseUrl).\n'
        'Internet connection check pannunga. (${e.runtimeType})',
      );
    }

    dynamic data;

    if (res.bodyBytes.isNotEmpty) {
      try {
        data = jsonDecode(utf8.decode(res.bodyBytes));
      } catch (_) {
        data = null;
      }
    }

    if (res.statusCode >= 200 && res.statusCode < 300) {
      return data;
    }

    if (res.statusCode == 401 && token != null) {
      onUnauthorized?.call();
    }

    throw ApiException(
      _message(data, res.statusCode),
      status: res.statusCode,
      data: data,
    );
  }

  String _message(dynamic data, int code) {
    if (data is Map) {
      if (data['detail'] != null) {
        return data['detail'].toString();
      }

      final parts = <String>[];

      data.forEach((key, value) {
        final text = value is List
            ? value.join(', ')
            : value.toString();

        parts.add('$key: $text');
      });

      if (parts.isNotEmpty) return parts.join('\n');
    }

    if (data is List && data.isNotEmpty) {
      return data.join(', ');
    }

    return 'Request failed ($code)';
  }
}
