from django.contrib.auth.base_user import BaseUserManager


class UserManager(BaseUserManager):
    """Manager for the clinic's custom User model."""

    use_in_migrations = True

    def _create_user(self, login_id, password, **extra_fields):
        if not login_id:
            raise ValueError("login_id phải được cung cấp.")

        role = extra_fields.get("role", "patient")
        employee = extra_fields.get("employee")
        employee_id = extra_fields.get("employee_id")
        if role != "patient" and employee is None and employee_id is None:
            raise ValueError(
                "Tài khoản nhân viên phải được liên kết với một hồ sơ Employee. "
                "Hãy tạo Employee trước khi tạo User."
            )
        if role == "patient" and (employee is not None or employee_id is not None):
            raise ValueError("Tài khoản patient không được liên kết với Employee.")

        login_id = str(login_id).strip()
        if role != "patient":
            login_id = login_id.lower()

        user = self.model(login_id=login_id, **extra_fields)
        user.set_password(password)
        user.full_clean()
        user.save(using=self._db)
        return user

    def create_user(self, login_id, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", extra_fields.get("role") == "admin")
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("status", "active")
        return self._create_user(login_id, password, **extra_fields)

    def create_superuser(self, login_id, password=None, **extra_fields):
        extra_fields.setdefault("role", "admin")
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("status", "active")
        if extra_fields.get("role") != "admin":
            raise ValueError("Superuser bắt buộc phải có role='admin'.")

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser phải có is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser phải có is_superuser=True.")
        if extra_fields.get("employee") is None and extra_fields.get("employee_id") is None:
            raise ValueError(
                "Admin bắt buộc có hồ sơ Employee. Hiện chưa dùng lệnh createsuperuser "
                "để tạo Admin đầu tiên; cần tạo Employee trước hoặc dùng lệnh khởi tạo "
                "Admin sẽ được bổ sung sau khi model Employee của N5 hoàn tất."
            )

        return self._create_user(login_id, password, **extra_fields)
