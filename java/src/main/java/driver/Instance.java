package driver;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.google.common.collect.ImmutableList;
import com.google.common.collect.ImmutableMap;
import dev.openfeature.contrib.providers.gofeatureflag.GoFeatureFlagProvider;
import dev.openfeature.contrib.providers.gofeatureflag.GoFeatureFlagProviderOptions;
import dev.openfeature.contrib.providers.gofeatureflag.bean.EvaluationType;
import dev.openfeature.contrib.providers.ofrep.OfrepProvider;
import dev.openfeature.contrib.providers.ofrep.OfrepProviderOptions;
import dev.openfeature.sdk.Client;
import dev.openfeature.sdk.EventDetails;
import dev.openfeature.sdk.FeatureProvider;
import dev.openfeature.sdk.FlagEvaluationDetails;
import dev.openfeature.sdk.ImmutableContext;
import dev.openfeature.sdk.MutableTrackingEventDetails;
import dev.openfeature.sdk.NoOpProvider;
import dev.openfeature.sdk.OpenFeatureAPI;
import dev.openfeature.sdk.ProviderEvent;
import dev.openfeature.sdk.Value;
import dev.openfeature.sdk.exceptions.OpenFeatureError;
import java.math.BigInteger;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.Consumer;

/** One SDK client with the events it has seen. */
final class Instance {
    record Options(Long pollIntervalMs, Long timeoutMs, Boolean disableDataCollection, Long dataFlushIntervalMs) {}

    record Config(String kind, String relayUrl, String apiKey, Options options) {}

    record Evaluation(String flagKey, String type, JsonNode defaultValue, Map<String, Object> context) {
        @com.fasterxml.jackson.annotation.JsonCreator
        static Evaluation of(
                @com.fasterxml.jackson.annotation.JsonProperty("flagKey") String flagKey,
                @com.fasterxml.jackson.annotation.JsonProperty("type") String type,
                @com.fasterxml.jackson.annotation.JsonProperty("default") JsonNode defaultValue,
                @com.fasterxml.jackson.annotation.JsonProperty("context") Map<String, Object> context) {
            return new Evaluation(flagKey, type, defaultValue, context);
        }
    }

    record Details(Number value, Map<String, Object> attributes) {}

    record Tracking(String name, Map<String, Object> context, Details details) {}

    record Event(int n, String type, List<String> flagsChanged, String message, String errorCode) {}

    record Events(List<Event> events, int last) {}

    private static final OpenFeatureAPI API = OpenFeatureAPI.getInstance();
    private static final AtomicLong DOMAINS = new AtomicLong();

    private final String domain;
    private final String kind;
    private final Client client;
    private final List<Event> events = new ArrayList<>();
    private final Map<ProviderEvent, Consumer<EventDetails>> handlers = new LinkedHashMap<>();

    private Instance(String domain, String kind) {
        this.domain = domain;
        this.kind = kind;
        this.client = API.getClient(domain);
    }

    static Instance create(String id, Config config) {
        if (config.relayUrl() == null || config.kind() == null) {
            throw Driver.bad("kind and relayUrl are required");
        }
        FeatureProvider provider;
        String domain = id + "#" + DOMAINS.incrementAndGet();
        try {
            provider = provider(config);
            API.setProviderAndWait(domain, provider);
        } catch (Driver.ApiException e) {
            throw e;
        } catch (Exception e) {
            release(domain);
            String code = e instanceof OpenFeatureError error ? error.getErrorCode().name() : "GENERAL";
            throw new Driver.ApiException(422, code, String.valueOf(e.getMessage()), e.getClass().getName());
        }
        Instance instance = new Instance(domain, config.kind());
        instance.listen(ProviderEvent.PROVIDER_READY, "ready");
        instance.listen(ProviderEvent.PROVIDER_CONFIGURATION_CHANGED, "configurationChanged");
        instance.listen(ProviderEvent.PROVIDER_ERROR, "error");
        instance.listen(ProviderEvent.PROVIDER_STALE, "stale");
        return instance;
    }

    private static FeatureProvider provider(Config config) throws Exception {
        Options options = config.options() == null ? new Options(null, null, null, null) : config.options();
        String key = config.apiKey() == null ? "" : config.apiKey();
        switch (config.kind()) {
            case "ofrep" -> {
                if (options.pollIntervalMs() != null || options.disableDataCollection() != null
                        || options.dataFlushIntervalMs() != null) {
                    throw Driver.bad("kind ofrep has the option timeoutMs only");
                }
                var builder = OfrepProviderOptions.builder().baseUrl(config.relayUrl());
                if (!key.isEmpty()) {
                    builder.headers(ImmutableMap.of("Authorization", ImmutableList.of("Bearer " + key)));
                }
                if (options.timeoutMs() != null) {
                    builder.requestTimeout(Duration.ofMillis(options.timeoutMs()));
                }
                return OfrepProvider.constructProvider(builder.build());
            }
            case "goff", "goff-inprocess" -> {
                boolean inProcess = config.kind().equals("goff-inprocess");
                if (!inProcess && options.pollIntervalMs() != null) {
                    throw Driver.bad("kind goff has no option pollIntervalMs");
                }
                var builder = GoFeatureFlagProviderOptions.builder()
                        .endpoint(config.relayUrl())
                        .evaluationType(inProcess ? EvaluationType.IN_PROCESS : EvaluationType.REMOTE);
                if (!key.isEmpty()) {
                    builder.apiKey(key);
                }
                if (options.timeoutMs() != null) {
                    builder.timeout(Math.toIntExact(options.timeoutMs()));
                }
                if (options.disableDataCollection() != null) {
                    builder.disableDataCollection(options.disableDataCollection());
                }
                if (options.dataFlushIntervalMs() != null) {
                    builder.flushIntervalMs(options.dataFlushIntervalMs());
                }
                if (options.pollIntervalMs() != null) {
                    builder.flagChangePollingIntervalMs(options.pollIntervalMs());
                }
                return new GoFeatureFlagProvider(builder.build());
            }
            default -> throw Driver.bad("unknown kind " + config.kind());
        }
    }

    private void listen(ProviderEvent event, String type) {
        Consumer<EventDetails> handler = details -> {
            synchronized (events) {
                events.add(new Event(events.size() + 1, type, details.getFlagsChanged(), details.getMessage(),
                        details.getErrorCode() == null ? null : details.getErrorCode().name()));
                events.notifyAll();
            }
        };
        handlers.put(event, handler);
        client.on(event, handler);
    }

    // binding another provider to the domain makes the SDK shut the old one down
    private static void release(String domain) {
        API.setProvider(domain, new NoOpProvider());
    }

    void close() {
        handlers.forEach(client::removeHandler);
        release(domain);
    }

    Events events(String query) throws InterruptedException {
        int after = 0;
        long waitMs = 0;
        if (query != null) {
            for (String pair : query.split("&")) {
                String[] parts = pair.split("=", 2);
                if (parts.length != 2 || !parts[1].matches("\\d{1,9}")) {
                    throw Driver.bad("after and waitMs must be numbers >= 0");
                }
                if (parts[0].equals("after")) {
                    after = Integer.parseInt(parts[1]);
                } else if (parts[0].equals("waitMs")) {
                    waitMs = Math.min(Long.parseLong(parts[1]), 60_000);
                }
            }
        }
        long deadline = System.nanoTime() + waitMs * 1_000_000;
        synchronized (events) {
            while (events.size() <= after) {
                long left = (deadline - System.nanoTime()) / 1_000_000;
                if (left <= 0) {
                    break;
                }
                events.wait(left);
            }
            return new Events(List.copyOf(events.subList(Math.min(after, events.size()), events.size())), events.size());
        }
    }

    JsonNode evaluate(Evaluation request) {
        JsonNode def = request.defaultValue();
        if (request.flagKey() == null || request.type() == null || def == null) {
            throw Driver.bad("flagKey, type and default are required");
        }
        var context = context(request.context());
        String flag = request.flagKey();
        return switch (request.type()) {
            case "boolean" -> answer(client.getBooleanDetails(flag, expect(def, def.isBoolean()).booleanValue(), context));
            case "string" -> answer(client.getStringDetails(flag, expect(def, def.isTextual()).textValue(), context));
            case "integer" -> answer(client.getIntegerDetails(flag, expect(def, def.isInt()).intValue(), context));
            case "float" -> answer(client.getDoubleDetails(flag, expect(def, def.isNumber()).doubleValue(), context));
            case "object" -> answer(client.getObjectDetails(
                    flag, toValue(Driver.JSON.convertValue(expect(def, def.isContainerNode()), Object.class)), context));
            default -> throw Driver.bad("unknown type " + request.type());
        };
    }

    // the context as the caller sent it: a targetingKey of any type stays what it is, and the SDK judges it
    private static ImmutableContext context(Map<String, Object> sent) {
        return new ImmutableContext(values(sent));
    }

    private static Map<String, Value> values(Map<?, ?> sent) {
        Map<String, Value> values = new HashMap<>();
        if (sent != null) {
            sent.forEach((name, value) -> values.put(name.toString(), toValue(value)));
        }
        return values;
    }

    void requireTracking() {
        if (kind.equals("ofrep")) {
            throw new Driver.ApiException(501, "NOT_SUPPORTED", "kind " + kind + " does not support tracking", null);
        }
    }

    void track(Tracking request) {
        if (request.name() == null || request.name().isEmpty()) {
            throw Driver.bad("name is required");
        }
        Details sent = request.details();
        var details = sent == null || sent.value() == null
                ? new MutableTrackingEventDetails()
                : new MutableTrackingEventDetails(sent.value());
        if (sent != null) {
            values(sent.attributes()).forEach(details::add);
        }
        client.track(request.name(), context(request.context()), details);
    }

    private static JsonNode expect(JsonNode value, boolean matches) {
        if (!matches) {
            throw Driver.bad("default does not have the type of the request");
        }
        return value;
    }

    private static Value toValue(Object value) {
        try {
            if (value instanceof Map<?, ?> map) {
                return new Value(new dev.openfeature.sdk.ImmutableStructure(values(map)));
            }
            if (value instanceof List<?> list) {
                return new Value(list.stream().map(Instance::toValue).toList());
            }
            if (value instanceof BigInteger || value instanceof Double number && !Double.isFinite(number)) {
                throw Driver.bad("the SDK cannot take the number " + value + " without changing it");
            }
            return value == null ? new Value() : Value.objectToValue(value);
        } catch (Driver.ApiException e) {
            throw e;
        } catch (Exception e) {
            throw Driver.bad("unsupported value: " + e.getMessage());
        }
    }

    private static Object plain(Object value) {
        if (!(value instanceof Value wrapped)) {
            return value;
        }
        if (wrapped.isStructure()) {
            Map<String, Object> fields = new LinkedHashMap<>();
            wrapped.asStructure().asMap().forEach((name, item) -> fields.put(name, plain(item)));
            return fields;
        }
        if (wrapped.isList()) {
            return wrapped.asList().stream().map(Instance::plain).toList();
        }
        return wrapped.isInstant() ? wrapped.asInstant().toString() : wrapped.asObject();
    }

    private static <T> JsonNode answer(FlagEvaluationDetails<T> details) {
        ObjectNode answer = Driver.JSON.createObjectNode();
        answer.set("value", Driver.JSON.valueToTree(plain(details.getValue())));
        put(answer, "variant", details.getVariant());
        put(answer, "reason", details.getReason());
        put(answer, "errorCode", details.getErrorCode() == null ? null : details.getErrorCode().name());
        put(answer, "errorMessage", details.getErrorMessage());
        if (details.getFlagMetadata() != null && !details.getFlagMetadata().asUnmodifiableMap().isEmpty()) {
            answer.set("flagMetadata", Driver.JSON.valueToTree(details.getFlagMetadata().asUnmodifiableMap()));
        }
        return answer;
    }

    private static void put(ObjectNode node, String name, String value) {
        if (value != null) {
            node.put(name, value);
        }
    }
}
