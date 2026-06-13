from app.core.config import get_settings
from app.services.synthetic_data_service import SyntheticDataService


def main() -> None:
    settings = get_settings()
    generator = SyntheticDataService(settings.synthetic_data_dir)
    paths = generator.create_all()
    print("Generated synthetic files:")
    for path in paths:
        print(f"- {path}")


if __name__ == "__main__":
    main()

