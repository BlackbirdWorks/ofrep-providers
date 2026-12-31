using System.Text.Json;
using System.Text.Json.Serialization;

namespace Driver;

internal sealed record Options(
    long? PollIntervalMs = null, long? TimeoutMs = null, bool? DisableDataCollection = null, long? DataFlushIntervalMs = null);

internal sealed record ClientConfig(string Kind, string RelayUrl, string? ApiKey = null, Options? Options = null);

internal sealed record Evaluation(
    string FlagKey, string Type, JsonElement Default, Dictionary<string, JsonElement>? Context = null);

internal sealed record TrackingDetails(double? Value = null, Dictionary<string, JsonElement>? Attributes = null);

internal sealed record Tracking(
    string Name, Dictionary<string, JsonElement>? Context = null, TrackingDetails? Details = null);

internal sealed record Details(
    [property: JsonIgnore(Condition = JsonIgnoreCondition.Never)] object? Value,
    string? Variant, string? Reason, string? ErrorCode, string? ErrorMessage, object? FlagMetadata);

internal sealed record Event(int N, string Type, IReadOnlyList<string>? FlagsChanged, string? Message, string? ErrorCode);

internal sealed record Events([property: JsonPropertyName("events")] IReadOnlyList<Event> Items, int Last);

internal sealed record Library(string Sdk, string Version);

internal sealed record Provider(string Kind, string Sdk, string Version, Library Openfeature);

internal sealed record Health(string Driver, IReadOnlyList<Provider> Providers);

internal sealed record Created(string Id, bool Ready);

internal sealed record ErrorBody(string Code, string Message, string? Class);

internal sealed record ErrorAnswer(ErrorBody Error);

internal sealed class ApiException(int status, string code, string message, string? errorClass) : Exception(message)
{
    public int Status => status;

    public string Code => code;

    public string? Class => errorClass;

    public static ApiException Bad(string message) => new(400, "BAD_REQUEST", message, null);
}
