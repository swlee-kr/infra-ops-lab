package com.infraops.monitoring;

import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class ApiController {

	private static final Logger log = LoggerFactory.getLogger(ApiController.class);

	@Value("${app.version:v1}")
	private String version;

	@Value("${HOSTNAME:local}")
	private String hostname;

	@GetMapping("/health")
	public Map<String, String> health() {
		return Map.of("status", "UP", "version", version, "hostname", hostname);
	}

	@GetMapping("/api/test")
	public Map<String, String> test() {
		return Map.of("message", "normal response", "version", version, "hostname", hostname);
	}

	@GetMapping("/api/slow")
	public Map<String, String> slow() throws InterruptedException {
		long delayMillis = 2_000;
		log.warn("Artificial latency requested: {} ms", delayMillis);
		Thread.sleep(delayMillis);
		return Map.of("message", "slow response", "delayMs", String.valueOf(delayMillis), "hostname", hostname);
	}

	@GetMapping("/api/error")
	public ResponseEntity<Map<String, String>> error() {
		log.error("Artificial server error requested");
		return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR)
				.body(Map.of("error", "intentional test error", "hostname", hostname));
	}

	@GetMapping("/api/version")
	public Map<String, String> version() {
		return Map.of("version", version, "hostname", hostname);
	}
}
